#!/bin/bash
# Creates everything DocAI uses on AWS, in this order:
#   private bucket, role, firewall, fixed address, server.
#   deploy/create.sh <domain> <git address of this repository>
# Run "aws login" first. deploy/delete.sh removes all of it again.
set -euo pipefail
export AWS_REGION=ap-southeast-2 AWS_PAGER="" MSYS_NO_PATHCONV=1
aws() { command aws "$@" | tr -d '\r'; }  # on Windows its lines end in \r\n
DOMAIN=$1 REPO=$2 TYPE=m7i-flex.large
TAGS="{Key=Project,Value=docai},{Key=Name,Value=docai}"

# Refuse before creating anything, rather than halfway.
eligible=$(aws ec2 describe-instance-types --instance-types $TYPE \
  --query "InstanceTypes[0].FreeTierEligible" --output text)
[ "$eligible" = True ] || { echo "$TYPE is not free tier eligible here"; exit 1; }
VPC=$(aws ec2 describe-vpcs --filters Name=is-default,Values=true --query "Vpcs[0].VpcId" --output text)
[ "$VPC" != None ] || { echo "No default network in $AWS_REGION"; exit 1; }
existing=$(aws ec2 describe-instances --query "Reservations[].Instances[].InstanceId" --output text \
  --filters Name=tag:Project,Values=docai Name=instance-state-name,Values=pending,running,stopping,stopped)
[ -z "$existing" ] || { echo "There is already a server: $existing"; exit 1; }

GIT_TERMINAL_PROMPT=0 git -c credential.helper= ls-remote "$REPO" >/dev/null || {
  echo "The server could not download $REPO without signing in"; exit 1; }
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
# Nova is called in us-east-1, wherever the server is.
PROFILE=arn:aws:bedrock:us-east-1:$ACCOUNT:inference-profile/us.amazon.nova-2-lite-v1:0

trap '[ $? = 0 ] || echo "Stopped partway. Run deploy/delete.sh before trying again."' EXIT
echo "1. Bucket"
BUCKET=docai-uploads-$(openssl rand -hex 6)
aws s3api create-bucket --bucket "$BUCKET" \
  --create-bucket-configuration LocationConstraint=$AWS_REGION >/dev/null
aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-policy --bucket "$BUCKET" --policy '{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "OnlyEncryptedConnections", "Effect": "Deny", "Principal": "*", "Action": "s3:*",
    "Resource": ["arn:aws:s3:::'"$BUCKET"'", "arn:aws:s3:::'"$BUCKET"'/*"],
    "Condition": {"Bool": {"aws:SecureTransport": "false"}}
  }]}'
aws s3api put-bucket-tagging --bucket "$BUCKET" --tagging "TagSet=[$TAGS]"

echo "2. Role"
aws iam create-role --role-name docai-server --tags Key=Project,Value=docai \
  --assume-role-policy-document '{
  "Version": "2012-10-17",
  "Statement": [{"Effect": "Allow", "Principal": {"Service": "ec2.amazonaws.com"},
                 "Action": "sts:AssumeRole"}]}' >/dev/null
# One model and the uploads folder of one bucket. "us." sends a request to any of several US
# regions, so the model is allowed in every region, but only through that one profile.
aws iam put-role-policy --role-name docai-server --policy-name docai --policy-document '{
  "Version": "2012-10-17",
  "Statement": [
    {"Effect": "Allow", "Action": "bedrock:InvokeModel",
     "Resource": "'"$PROFILE"'"},
    {"Effect": "Allow", "Action": "bedrock:InvokeModel",
     "Resource": "arn:aws:bedrock:*::foundation-model/amazon.nova-2-lite-v1:0",
     "Condition": {"StringEquals": {"bedrock:InferenceProfileArn": "'"$PROFILE"'"}}},
    {"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
     "Resource": "arn:aws:s3:::'"$BUCKET"'/uploads/*"}
  ]}'
# Lets us run commands on the server without SSH or an open port.
aws iam attach-role-policy --role-name docai-server \
  --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
aws iam create-instance-profile --instance-profile-name docai-server \
  --tags Key=Project,Value=docai >/dev/null
aws iam add-role-to-instance-profile --instance-profile-name docai-server --role-name docai-server

echo "3. Firewall: only 80 and 443"
GROUP=$(aws ec2 create-security-group --group-name docai-web --description "DocAI web" \
  --vpc-id "$VPC" --query GroupId --output text \
  --tag-specifications "ResourceType=security-group,Tags=[$TAGS]")
for port in 80 443; do
  aws ec2 authorize-security-group-ingress --group-id "$GROUP" --protocol tcp --port $port \
    --cidr 0.0.0.0/0 >/dev/null
done

echo "4. Fixed address"
read -r ADDRESS_ID ADDRESS < <(aws ec2 allocate-address --query "[AllocationId,PublicIp]" \
  --output text --tag-specifications "ResourceType=elastic-ip,Tags=[$TAGS]")

echo "5. Server"
IMAGE=$(aws ssm get-parameter --query Parameter.Value --output text --name \
  /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id)
# AWS swaps the server's first, temporary address for the fixed one. Wait for that, because the
# swap would break a download.
SETUP="#!/bin/bash
until [ \"\$(curl -s -m 5 https://checkip.amazonaws.com)\" = $ADDRESS ]; do sleep 5; done
git clone $REPO /opt/docai && bash /opt/docai/deploy/server-setup.sh $DOMAIN $BUCKET $AWS_REGION"
# A new role takes a few seconds to be usable, so try a few times.
# Metadata: only the newer, safer version. Two hops, because containers are one hop further away.
for try in 1 2 3 4 5 6; do
  SERVER=$(aws ec2 run-instances --image-id "$IMAGE" --instance-type $TYPE \
    --iam-instance-profile Name=docai-server --security-group-ids "$GROUP" \
    --metadata-options HttpTokens=required,HttpPutResponseHopLimit=2 \
    --instance-initiated-shutdown-behavior stop \
    --block-device-mappings "DeviceName=/dev/sda1,Ebs={VolumeSize=30,VolumeType=gp3,Encrypted=true,DeleteOnTermination=true}" \
    --tag-specifications "ResourceType=instance,Tags=[$TAGS]" "ResourceType=volume,Tags=[$TAGS]" \
    --user-data "$SETUP" --query "Instances[0].InstanceId" --output text) && break
  [ $try -lt 6 ] || exit 1
  sleep 10
done
aws ec2 wait instance-running --instance-ids "$SERVER"
aws ec2 associate-address --instance-id "$SERVER" --allocation-id "$ADDRESS_ID" >/dev/null

echo
echo "Server:  $SERVER"
echo "Bucket:  $BUCKET"
echo "Address: $ADDRESS   <- enter this for $DOMAIN"

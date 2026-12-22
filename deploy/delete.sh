#!/bin/bash
# Deletes everything deploy/create.sh made: the server with its database, and every uploaded file.
# There is no way back. Run "aws login" first.
set -euo pipefail
export AWS_REGION=ap-southeast-2 AWS_PAGER="" MSYS_NO_PATHCONV=1
aws() { command aws "$@" | tr -d '\r'; }  # on Windows its lines end in \r\n
TAG=Name=tag:Project,Values=docai
text() { "$@" --output text; }

SERVERS=$(text aws ec2 describe-instances --query "Reservations[].Instances[].InstanceId" \
  --filters $TAG Name=instance-state-name,Values=pending,running,shutting-down,stopping,stopped)
ADDRESSES=$(text aws ec2 describe-addresses --filters $TAG --query "Addresses[].AllocationId")
GROUPS_=$(text aws ec2 describe-security-groups --filters $TAG --query "SecurityGroups[].GroupId")
BUCKETS=$(text aws s3api list-buckets --query "Buckets[?starts_with(Name, 'docai-uploads-')].Name")
printf 'Servers:   %s\nAddresses: %s\nFirewall:  %s\nBuckets:   %s\nRole:      docai-server\n' \
  "$SERVERS" "$ADDRESSES" "$GROUPS_" "$BUCKETS"
read -rp 'Type "delete" to remove all of this for good: ' answer
[ "$answer" = delete ] || exit 1

for id in $SERVERS; do
  aws ec2 terminate-instances --instance-ids "$id" >/dev/null
  aws ec2 wait instance-terminated --instance-ids "$id"
done
for id in $ADDRESSES; do aws ec2 release-address --allocation-id "$id"; done
for id in $GROUPS_; do aws ec2 delete-security-group --group-id "$id" >/dev/null; done
for name in $BUCKETS; do aws s3 rb "s3://$name" --force >/dev/null; done
if aws iam get-role --role-name docai-server >/dev/null 2>&1; then
  aws iam remove-role-from-instance-profile --instance-profile-name docai-server \
    --role-name docai-server || true
  aws iam delete-instance-profile --instance-profile-name docai-server || true
  aws iam detach-role-policy --role-name docai-server \
    --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore || true
  aws iam delete-role-policy --role-name docai-server --policy-name docai || true
  aws iam delete-role --role-name docai-server
fi

echo "Left over (terminated servers can stay listed for about an hour):"
aws resourcegroupstaggingapi get-resources --tag-filters Key=Project,Values=docai \
  --query "ResourceTagMappingList[].ResourceARN" --output text
# That list never includes roles.
aws iam list-roles --query "Roles[?RoleName=='docai-server'].Arn" --output text

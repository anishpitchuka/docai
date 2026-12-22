"""Uploads in S3, with a stand-in for the bucket, and organisations created from the server."""

import subprocess
import sys
from uuid import UUID

import pdfs
import pytest
from botocore.exceptions import ClientError
from conftest import PASSWORD
from sqlalchemy import text

from app import storage
from app.config import settings
from app.db import SessionLocal, engine, set_tenant
from app.new_organisation import create


class Bucket:
    def __init__(self):
        self.files, self.copies = {}, []

    def upload_fileobj(self, source, bucket, key):
        self.files[bucket, key] = source.read()

    def download_file(self, bucket, key, path):
        self.copies.append(path)
        with open(path, "wb") as target:
            target.write(self.files[bucket, key])

    def delete_object(self, Bucket, Key):
        del self.files[Bucket, Key]


@pytest.fixture
def bucket(monkeypatch):
    fake = Bucket()
    monkeypatch.setattr(storage, "s3", lambda: fake)
    monkeypatch.setattr(settings, "s3_bucket", "private")
    return fake


def test_a_document_lives_in_s3_from_upload_to_deletion(
    client, signup, upload, run_worker, bucket, tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "upload_dir", tmp_path)
    admin = signup()
    data = pdfs.normal()
    document = upload(admin, data, filename="../../evil.pdf")
    url = f"/documents/{document['id']}"
    key = f"uploads/{admin.tenant_id}/{document['id']}.pdf"
    assert bucket.files == {("private", key): data}
    run_worker()
    assert client.get(url, headers=admin.headers).json()["status"] == "ready"
    page = client.get(f"{url}/pages/1", headers=admin.headers)
    assert page.status_code == 200 and page.content.startswith(b"\x89PNG")
    # Nothing is left on this machine.
    assert len(bucket.copies) == 2
    assert not any(storage.Path(copy).exists() for copy in bucket.copies)
    assert list(tmp_path.iterdir()) == []
    assert client.delete(url, headers=admin.headers).status_code == 204
    assert bucket.files == {}


def test_when_s3_is_down_nothing_is_lost_and_it_can_be_tried_again(
    client, signup, upload, run_worker, bucket, monkeypatch
):
    admin = signup()
    document = upload(admin, pdfs.normal())
    url = f"/documents/{document['id']}"

    def status():
        return client.get(url, headers=admin.headers).json()["status"]

    def refuse(*_, **__):
        raise ClientError({"Error": {"Code": "AccessDenied"}}, "S3")

    with monkeypatch.context() as down:
        for call in ("upload_fileobj", "download_file", "delete_object"):
            down.setattr(bucket, call, refuse)
        # The document stays in the queue, not failed for good.
        with pytest.raises(storage.StorageDown):
            run_worker()
        assert status() == "processing"
        file = {"file": ("a.pdf", pdfs.normal(), "application/pdf")}
        assert client.post("/documents", files=file, headers=admin.headers).status_code == 503
        assert client.delete(url, headers=admin.headers).status_code == 503
    # The failed upload left no document, and the failed delete left this one.
    assert len(client.get("/documents", headers=admin.headers).json()) == 1
    with SessionLocal.begin() as session:
        set_tenant(session, UUID(admin.tenant_id))
        session.execute(text("UPDATE documents SET heartbeat_at = now() - interval '1 hour'"))
    run_worker()
    assert status() == "ready"


def test_an_upload_holds_no_database_connection_while_the_file_is_sent(
    signup, upload, bucket, monkeypatch
):
    held = []
    monkeypatch.setattr(bucket, "upload_fileobj", lambda *_: held.append(engine.pool.checkedout()))
    upload(signup(), pdfs.normal())
    assert held == [0]


def test_a_stalled_transfer_is_given_up_quickly_and_in_the_right_region(monkeypatch):
    monkeypatch.setattr(settings, "s3_region", "ap-southeast-2")
    client = storage.s3.__wrapped__()
    assert client.meta.region_name == "ap-southeast-2"
    config = client.meta.config
    assert (config.connect_timeout, config.read_timeout) == (5, 10)


def test_another_tenant_never_reaches_the_bucket(client, signup, upload, run_worker, bucket):
    document = upload(signup(), pdfs.normal())
    run_worker()
    bucket.copies.clear()
    url = f"/documents/{document['id']}"
    stranger = signup().headers
    assert client.get(f"{url}/pages/1", headers=stranger).status_code == 404
    assert client.delete(url, headers=stranger).status_code == 404
    assert bucket.copies == [] and len(bucket.files) == 1


def test_an_organisation_can_be_created_while_sign_up_is_closed(client, monkeypatch):
    monkeypatch.setattr(settings, "allow_signup", False)
    email = "server-made@example.com"
    password = create("Made on the server", email)
    token = client.post("/auth/login", json={"email": email, "password": password})
    headers = {"Authorization": f"Bearer {token.json()['access_token']}"}
    me = client.get("/auth/me", headers=headers).json()
    assert (me["organisation"], me["role"]) == ("Made on the server", "admin")
    # The temporary password opens nothing until it is changed.
    assert client.get("/documents", headers=headers).status_code == 403
    change = {"current_password": password, "new_password": PASSWORD}
    assert client.post("/auth/change-password", json=change, headers=headers).status_code == 204
    assert client.get("/documents", headers=headers).status_code == 200


def test_running_locally_never_loads_the_aws_library(client):
    code = "import sys, app.main, app.worker; sys.exit('boto3' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0

from fastapi import FastAPI
from fastapi.testclient import TestClient

from virthouse.api.v1 import vms
from virthouse.vm.models import RuntimeRecord


def test_directory_scope_and_refresh(tmp_path, monkeypatch):
    disk = tmp_path / 'demo.qcow2'
    disk.write_bytes(b'123')
    (tmp_path / 'other.qcow2').touch()
    app = FastAPI()
    app.include_router(vms.router)
    app.state.vms = {'demo': RuntimeRecord(id='demo', name='demo', status='ready', cpus=1,
        memory_mb=1024, base_image='base.qcow2', overlay=str(disk), qga_socket='demo.sock')}

    async def sample(socket):
        assert socket == 'demo.sock'
        return {'path': '/home/virthouse', 'entries': []}

    monkeypatch.setattr(vms, 'guest_directory', sample)
    url = '/vms/demo/directory'
    with TestClient(app, base_url='http://localhost', client=('127.0.0.1', 5000)) as client:
        assert client.get(url, headers={'Origin': 'https://other.example'}).status_code == 403
        assert client.get(url).json()['path'] == '/home/virthouse'
        response = client.get(url + '?runtime=true')
        assert response.headers['cache-control'] == 'no-store'
        rows = response.json()['entries']
        assert [(row['name'], row['size']) for row in rows] == [(str(disk), 3)]
        disk.write_bytes(b'12345')
        assert client.get(url + '?runtime=true').json()['entries'][0]['size'] == 5

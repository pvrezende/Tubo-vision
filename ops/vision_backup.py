"""Versioned backup for the single Elgin station. Station mounts are read-only."""
import hashlib
import os
import json
import logging
from pathlib import Path
import re
import sys
import time
import zlib

import pytds
import yaml
from sqlalchemy import create_engine, text
from app.elgin_db import elgin_url, connection_options

ROOT = Path('/station')
CONFIG = ('camera_image_settings.json default.yaml inspection_settings.json instances.yaml '
          'last_model.json production_extra.json production_shifts.json production_work.json '
          'roi_linha_1.json roi_linha_2.json selected_camera.json '
          'selected_camera_linha_1.json selected_camera_linha_2.json').split()
DDL = """
IF OBJECT_ID('dbo.vision_files','U') IS NULL
 CREATE TABLE dbo.vision_files (
 sha256 char(64) PRIMARY KEY, content varbinary(max) NOT NULL);
IF OBJECT_ID('dbo.vision_snapshots','U') IS NULL
 CREATE TABLE dbo.vision_snapshots (
 revision bigint IDENTITY PRIMARY KEY, created_utc datetime2 DEFAULT SYSUTCDATETIME() NOT NULL,
 manifest nvarchar(max) NOT NULL, model_count int NOT NULL, reference_count int NOT NULL);
"""
def digest(data):
    return hashlib.sha256(data).hexdigest()

def png(data):
    if not data.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ValueError('invalid PNG')
    pos = 8
    while pos < len(data):
        end = pos + 8 + int.from_bytes(data[pos:pos+4], 'big')
        if end+4 > len(data) or zlib.crc32(data[pos+4:end]) != int.from_bytes(data[end:end+4],'big'):
            raise ValueError('PNG checksum')
        if data[pos+4:pos+8] == b'IEND':
            return
        pos = end+4
    raise ValueError('incomplete PNG')

def capture(root):
    files = {}
    def add(path):
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError('unexpected link')
        raw = path.read_bytes()
        files[path.relative_to(root).as_posix()] = raw
        if path.suffix.lower() == '.png':
            return png(raw)
        value = yaml.safe_load(raw) if path.suffix == '.yaml' else json.loads(raw)
        if not isinstance(value,dict) or not value:
            raise ValueError('empty configuration')
        if re.search(r'(?i)"(?:password|passwd|token|secret|api_key|senha)"\s*:|://[^/\s"]+@', json.dumps(value)):
            raise ValueError('sensitive field')
        return value
    for name in CONFIG:
        add(root/'configs'/name)
    add(root/'ngrejeito_config.json')
    counts = {}
    for folder in sorted((root/'models').iterdir()):
        if not folder.is_dir() or folder.name == '.keep':
            continue
        add(folder/'metadata.json')
        refs = [p for p in (folder/'refs').iterdir() if p.suffix.lower()=='.png']
        for path in refs:
            add(path)
        counts[folder.name] = len(refs)
    if not counts or not sum(counts.values()):
        raise ValueError('empty catalog')
    manifest = json.dumps(dict(files={k:digest(v) for k,v in files.items()},
                               references=counts), sort_keys=True)
    return manifest, files

def publish(engine, manifest, files):
    counts = json.loads(manifest)['references']
    with engine.begin() as db:
        if db.scalar(text('SELECT DB_NAME()')) != os.environ['DB_NAME']:
            raise ValueError('wrong database')
        db.execute(text(DDL))
        previous = db.execute(text('SELECT TOP 1 revision,manifest FROM dbo.vision_snapshots WITH (UPDLOCK,HOLDLOCK) ORDER BY revision DESC')).first()
        if previous and previous.manifest == manifest:
            return previous.revision
        for sha,raw in {digest(v):v for v in files.values()}.items():
            db.execute(text("""IF NOT EXISTS (SELECT 1 FROM dbo.vision_files WHERE sha256=:sha)
                INSERT dbo.vision_files(sha256,content) VALUES(:sha,:data)"""),
                dict(sha=sha,data=pytds.Binary(raw)))
        rev = db.scalar(text("""INSERT dbo.vision_snapshots(manifest,model_count,reference_count)
                    OUTPUT inserted.revision VALUES(:m,:n,:r)"""),
                    dict(m=manifest,n=len(counts),r=sum(counts.values())))
        if restore(db,rev) != files:
            raise ValueError('round trip failed')
        return rev

def restore(db, rev):
    m = json.loads(db.scalar(text('SELECT manifest FROM dbo.vision_snapshots WHERE revision=:r'),dict(r=rev)))
    result = {}
    for path,sha in m['files'].items():
        if path.startswith('/') or '..' in path.split('/') or '\\' in path or ':' in path:
            raise ValueError('invalid path')
        raw = bytes(db.scalar(text('SELECT content FROM dbo.vision_files WHERE sha256=:s'),dict(s=sha)))
        if digest(raw)!=sha:
            raise ValueError('corrupt data')
        result[path] = raw
    return result

def main():
    engine = create_engine(elgin_url(),connect_args=connection_options(),hide_parameters=True,pool_pre_ping=True)
    if len(sys.argv)>1:
        with engine.connect() as db:
            if sys.argv[1]=='list':
                for row in db.execute(text('SELECT TOP 30 revision,created_utc,model_count,reference_count FROM dbo.vision_snapshots ORDER BY revision DESC')):
                    print(*row)
                return
            rev = int(sys.argv[2])
            files = restore(db,rev)
            if sys.argv[1]=='export':
                dest = Path('/export' if Path('/export').is_dir() else '/tmp')/('recovery-'+str(rev))
                dest.mkdir(mode=0o700)
                for path,raw in files.items():
                    p = dest/path
                    p.parent.mkdir(parents=True,exist_ok=True)
                    p.write_bytes(raw)
                    if p.name=='metadata.json':
                        (p.parent/'refs').mkdir(exist_ok=True)
                if capture(dest)[1]!=files:
                    raise ValueError('invalid export')
                print(dest)
            elif sys.argv[1]=='verify':
                if files!=capture(ROOT)[1]:
                    raise ValueError('local files differ')
                print('verified',len(files),digest(files['configs/inspection_settings.json']))
            else:
                raise ValueError('unknown action')
        return
    last = None
    while True:
        try:
            manifest,files = capture(ROOT)
            if manifest != last:
                time.sleep(4)
                if capture(ROOT)[0]!=manifest:
                    continue
                rev = publish(engine,manifest,files)
                last = manifest
                print('SQL verified revision',rev,'files',len(files),flush=True)
            Path('/tmp/vision-ok').touch()
        except Exception as error:
            logging.error('Backup pending (%s), retry in 30 seconds',type(error).__name__)
        time.sleep(30)

if __name__=='__main__':
    main()

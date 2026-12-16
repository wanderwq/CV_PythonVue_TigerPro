import hashlib
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from services import cpu_asr


class ParakeetDownloadTests(unittest.TestCase):
    def test_verify_archive_before_publishing(self):
        key = 'parakeet-tdt-0p6b-v3-int8'
        spec = cpu_asr.CPU_ASR_MODELS[key]
        data = BytesIO()
        with tarfile.open(fileobj=data, mode='w:bz2') as archive:
            for name in spec['files']:
                entry = tarfile.TarInfo('model/' + name)
                entry.size = 1
                archive.addfile(entry, BytesIO(b'x'))
        raw = data.getvalue()
        with TemporaryDirectory() as folder, patch('requests.get') as get, patch.dict(
            spec, archive_bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(),
            expanded_bytes=1024,
        ):
            response = get.return_value.__enter__.return_value
            response.iter_content.return_value = [raw[:-1], bytes([raw[-1] ^ 1])]
            with self.assertRaisesRegex(ValueError, '校验失败'):
                cpu_asr.download_model(key, folder)
            self.assertEqual(list(Path(folder).iterdir()), [])
            response.iter_content.return_value = [raw[:10], raw[10:]]
            self.assertEqual(cpu_asr.download_model(key, folder), len(spec['files']))
            self.assertEqual({p.name for p in Path(folder).iterdir()}, set(spec['files']))

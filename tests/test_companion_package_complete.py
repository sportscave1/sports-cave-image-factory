import io
import json
import re
from zipfile import ZipFile

from upload_companion_page import extension_package


def test_download_contains_every_manifest_script():
    with ZipFile(io.BytesIO(extension_package())) as bundle:
        manifest=json.loads(bundle.read('manifest.json'))
        required={manifest['background']['service_worker']}
        for script in manifest['content_scripts']:
            required.update(script['js'])
        # Background modules are transitive imports, not manifest entries.
        for filename in list(bundle.namelist()):
            if filename.endswith('.js'):
                required.update(re.findall(r"importScripts\(['\"]([^'\"]+)['\"]\)", bundle.read(filename).decode()))
        assert required.issubset(bundle.namelist())
        assert {'queue-wake.js','ad-repair.js'}.issubset(bundle.namelist())

import os, sys, tempfile, unittest, zipfile, json
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "hub"))
from brickhub import store as store_mod

class StoreKeepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        for name in ("APPS_DIR","DATA_DIR","KEPT_DATA_DIR","PORTS_DIR",
                     "LAUNCHERS_DIR","REGISTRY_FILE","CATALOG_FILE"):
            setattr(store_mod, name, os.path.join(self.tmp, name.lower()))
        os.makedirs(store_mod.APPS_DIR)
        self.store = store_mod.Store.__new__(store_mod.Store)
        self.store.registry = {}; self.store._apps_cache = None
    def pkg(self, version):
        path = os.path.join(self.tmp, "pkg-%s.zip" % version)
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("brickhub-manifest.json", json.dumps(
                {"version": version, "install_dir": "demo",
                 "keep": ["captures"]}))
            zf.writestr("app.py", "# %s" % version)
            zf.writestr("captures/sample.sub", "from package")
        return path
    def test_keep_survives_update_and_failure(self):
        entry = {"id": "demo", "name": "Demo"}
        self.store.install_package(entry, self.pkg("1"))
        cap = os.path.join(store_mod.APPS_DIR, "demo", "captures",
                           "mine.sub")
        with open(cap, "w") as fh: fh.write("user data")
        self.store.install_package(entry, self.pkg("2"))
        self.assertEqual(open(cap).read(), "user data")
        # failed swap (staging move blows up) still restores keep
        orig = store_mod.shutil.move
        def boom(src, dst):
            if "staging" in src: raise OSError("simulated fuse_hidden")
            return orig(src, dst)
        store_mod.shutil.move = boom
        try:
            with self.assertRaises(OSError):
                self.store.install_package(entry, self.pkg("3"))
        finally:
            store_mod.shutil.move = orig
        self.assertEqual(open(cap).read(), "user data")

if __name__ == "__main__":
    unittest.main()

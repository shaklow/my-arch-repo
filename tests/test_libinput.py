from pathlib import Path
import runpy
import sys
import unittest

scripts = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(scripts))
stage = runpy.run_path(str(scripts / 'stage-libinput.py'))
arch = "pkgver=1.34.0\npkgrel=2\nb2sums=('" + 'a'*128 + "')\n"


class Libinput(unittest.TestCase):
    def test_update(self):
        recipe = stage['recipe_for']('1.34.0-2', arch + 'build() { unexpected; }')
        self.assertIn('pkgver=1.34.0\npkgrel=2.', recipe)
        self.assertIn('a'*128, recipe)
        self.assertIn('?signed#tag=$pkgver', recipe)
        self.assertNotIn('unexpected', recipe)
        self.assertIn('edge-drag.patch', recipe)

    def test_invalid_versions(self):
        for version in ['1.34.0-rc1', '1.34.0-1;echo', '2:1.34.0-1']:
            with self.assertRaises(ValueError):
                stage['target'](version)

    def test_mismatch(self):
        for data in [arch.replace('1.34.0', '1.35.0'), arch.replace('a'*128, 'SKIP'), arch*2]:
            with self.assertRaises(ValueError):
                stage['recipe_for']('1.34.0-2', data)

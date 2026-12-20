from pathlib import Path
import runpy
import sys
import unittest

scripts = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(scripts))
stage = runpy.run_path(str(scripts / 'stage-gslapper.py'))
recipe_for = stage['recipe_for']
release = dict(tag_name='v9.8.7', draft=False, prerelease=False)
upstream = "pkgver=9.8.7\nsha256sums=('" + 'a'*64 + "')\n"


class GSlapper(unittest.TestCase):
    def test_only_version_and_hash(self):
        result = recipe_for(release, upstream + 'build() { unexpected; }')
        self.assertIn(upstream.splitlines()[1], result)
        self.assertIn('pkgver=9.8.7\n', result)
        self.assertNotIn('unexpected', result)

    def test_reject(self):
        for info, data in [(dict(release, draft=True), upstream),
                           (dict(release, tag_name='v9.8.7-rc'), upstream),
                           (release, upstream.replace('9.8.7', '9.8.8')),
                           (release, upstream.replace('a'*64, 'SKIP'))]:
            with self.assertRaises(ValueError):
                recipe_for(info, data)

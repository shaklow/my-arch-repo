from pathlib import Path
import runpy
import sys
import unittest

scripts = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(scripts))
stage = runpy.run_path(str(scripts / 'stage-phonewave.py'))
transform = stage['transform']
sample = ['base', 'denial', *stage['GRAPHICS'], 'new-app>=2']


class TestPhonewave(unittest.TestCase):
    def test_substitution(self):
        self.assertEqual(transform(sample), ['base', 'denial', 'mesa', 'vulkan-freedreno',
                                             'vulkan-mesa-implicit-layers', 'new-app>=2'])

    def test_optional_apps(self):
        keep = ['denial-app-clock', 'denial-app-gallery', 'phonewave-system']
        for apps in (['denial-app-files', 'vector5'], ['denial-app-files>=1', 'vector5=2'],
                     ['denial-app-browser'], []):
            self.assertEqual(transform(sample + apps + keep), transform(sample) + keep)

    def test_stop_on_changes(self):
        for deps in (sample[:-2], sample + ['lib32-mesa-denial'], sample + ['vulkan-extra'],
                     sample + ['phonewave-image'], sample + ['bad\nline']):
            with self.subTest(deps=deps), self.assertRaises(ValueError):
                transform(deps)

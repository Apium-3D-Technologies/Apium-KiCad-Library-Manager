"""Native output names are stable across supported operating systems."""
import unittest

from apium_lib.build import binary_name


class BuildOutputTests(unittest.TestCase):
    def test_native_platform_and_architecture_names(self):
        for system, label in (("Windows", "win"), ("Darwin", "mac"), ("Linux", "linux")):
            for machine, arch in (("AMD64", "amd64"), ("x86_64", "amd64"), ("arm64", "arm64"), ("aarch64", "arm64")):
                with self.subTest(system=system, machine=machine):
                    self.assertEqual(binary_name(system, machine), f"Apium_KiCad_Library_Manager_{label}_{arch}")

    def test_unsupported_targets_are_rejected(self):
        with self.assertRaises(ValueError): binary_name("Windows", "x86")
        with self.assertRaises(ValueError): binary_name("FreeBSD", "amd64")


if __name__ == "__main__":
    unittest.main()

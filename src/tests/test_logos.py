"""Logo contour fidelity, immutable families, transactions and merge ownership."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PyQt5.QtGui import QImage, QColor, QFont, QFontDatabase
from PyQt5.QtWidgets import QApplication
from shapely import Polygon, union_all

from apium_lib import config
from apium_lib.git_service import GitService
from apium_lib.logo_geometry import (LogoRecipe, LogoError, LogoCancelled, convert_logo, load_geometry,
                                     footprint_content, footprint_name, digest, MODES, DEFAULT_SIZES)
from apium_lib.logo_catalog import families, family_state, load_presets, validate_logos, search_families
from apium_lib.logo_ops import create_family, add_variants, delete_variants, save_presets
from apium_lib.library_transactions import validate_assets, file_hash, state_dir
from apium_lib.library_ops import update_symbol_properties, remove_part
from apium_lib.semantic_merge import coupled_logo_conflicts
from apium_lib.sexpr import parse

SVG = b'''<svg xmlns="http://www.w3.org/2000/svg" width="100" height="60" viewBox="0 0 100 60">
<path fill="black" fill-rule="evenodd" d="M10 10H90V50H10Z M30 20H70V40H30Z"/></svg>'''


class LogoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        if not QFontDatabase().families():
            font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/arial.ttf"
            if font.exists():
                QFontDatabase.addApplicationFont(str(font))
                cls.app.setFont(QFont("Arial", 10))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.env = patch.dict(os.environ, {"APIUM_MANAGER_STATE_ROOT": str(self.base / "state"),
                                          "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        self.env.start()
        root = self.base / "library"
        (root / "Test.pretty").mkdir(parents=True)
        (root / "Test.kicad_sym").write_text('(kicad_symbol_lib (symbol "P" (property "Value" "Test")))', encoding="utf-8")
        self.library = config.LibraryPaths.discover(root)
        self.source = self.base / "source.svg"
        self.source.write_bytes(SVG)
        self.converted = convert_logo(self.source, LogoRecipe(quality="draft"))

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def create(self, sizes=(10,), modes=(("F", "SilkS"),)):
        return create_family(self.library, self.converted, "My Logo", sizes, modes, "Description", "brand icon")[0]

    def test_contours_preserve_hole_and_center_and_crop(self):
        shape, meta = load_geometry(self.converted.geometry)
        self.assertAlmostEqual(meta["width"], 1)
        self.assertAlmostEqual(meta["height"], .5, delta=.005)
        self.assertEqual(sum(len(p.interiors) for p in shape.geoms), 1)
        self.assertAlmostEqual(shape.centroid.x, 0, delta=.001)
        self.assertAlmostEqual(shape.centroid.y, 0, delta=.001)
        full = convert_logo(self.source, LogoRecipe(crop=False, quality="draft"))
        self.assertAlmostEqual(load_geometry(full.geometry)[1]["height"], .6, delta=.005)

    def test_back_side_is_mirrored_and_source_is_immutable(self):
        self.source.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 60"><path d="M10 10H90L10 50Z"/></svg>')
        converted = convert_logo(self.source, LogoRecipe(quality="draft"))
        centers = []
        for side in ("F", "B"):
            tree = parse(footprint_content("Asymmetric", converted.geometry, 10, side, "SilkS", "a8888b0d-7861-4200-9b46-3d6ee9dff113"))
            polygons = []
            for node in tree.children:
                if node.kind == "fp_poly":
                    pts = next(c for c in node.children if c.kind == "pts")
                    polygons.append(Polygon([(float(p.value()), float(p.value(2))) for p in pts.children]))
            centers.append(union_all(polygons).centroid.x)
        self.assertGreater(abs(centers[0]), .5)
        self.assertAlmostEqual(centers[0], -centers[1])
        identifier = self.create()
        source = self.library.logo_assets / identifier / "source.svg"
        source.write_bytes(b"changed")
        with self.assertRaises(LogoError):
            add_variants(self.library, identifier, [20], [("F", "Cu")], family_state(self.library, identifier))

    def test_inversion_and_external_svg_resources(self):
        plain = convert_logo(self.source, LogoRecipe(crop=False, quality="draft"))
        negative = convert_logo(self.source, LogoRecipe(invert=True, crop=False, quality="draft"))
        area = load_geometry(plain.geometry)[0].area + load_geometry(negative.geometry)[0].area
        self.assertAlmostEqual(area, .6, delta=.005)
        self.source.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><image href="file:///missing.png"/></svg>')
        with self.assertRaises(LogoError):
            convert_logo(self.source)

    def test_raster_formats_transparency_inversion_and_bad_input(self):
        image = QImage(24, 16, QImage.Format_ARGB32)
        image.fill(QColor("white"))
        for x in range(4, 20):
            for y in range(4, 12):
                image.setPixelColor(x, y, QColor("black"))
        for suffix in ("png", "jpg", "bmp"):
            path = self.base / ("image." + suffix)
            self.assertTrue(image.save(str(path)))
            result = convert_logo(path, LogoRecipe(quality="draft"))
            self.assertGreater(load_geometry(result.geometry)[0].area, 0)
        image.fill(QColor(255, 255, 255, 0))
        for x in range(4, 20):
            for y in range(4, 12):
                image.setPixelColor(x, y, QColor("white"))
        image.save(str(self.base / "alpha.png"))
        result = convert_logo(self.base / "alpha.png")
        self.assertGreater(load_geometry(result.geometry)[0].area, 0)
        with self.assertRaises(LogoCancelled):
            convert_logo(self.source, cancel=lambda: True)
        self.source.write_bytes(b"bad svg")
        with self.assertRaises(LogoError):
            convert_logo(self.source)

    def test_dxf_modelspace_import_and_unsupported_entities(self):
        import ezdxf
        document = ezdxf.new()
        document.modelspace().add_lwpolyline([(0, 0), (10, 0), (10, 5), (0, 5)], close=True)
        path = self.base / "drawing.dxf"
        document.saveas(path)
        result = convert_logo(path, LogoRecipe(quality="draft"))
        self.assertGreater(load_geometry(result.geometry)[0].area, 0)
        document.saveas(path, fmt="bin")
        result = convert_logo(path, LogoRecipe(quality="draft"))
        self.assertGreater(load_geometry(result.geometry)[0].area, 0)
        document.modelspace().add_line((0, 0, 2), (3, 3, 2))
        document.saveas(path)
        with self.assertRaises(LogoError):
            convert_logo(path)

    def test_all_layer_modes_are_native_graphics_and_repeatable(self):
        identifier = "a8888b0d-7861-4200-9b46-3d6ee9dff113"
        for side in ("F", "B"):
            for mode, layers in MODES.items():
                content = footprint_content("Name", self.converted.geometry, 10, side, mode, identifier)
                self.assertEqual(content, footprint_content("Name", self.converted.geometry, 10, side, mode, identifier))
                tree = parse(content)
                self.assertFalse(any(n.kind == "pad" for n in tree.children))
                polygons = [n for n in tree.children if n.kind == "fp_poly"]
                actual = {next(c for c in n.children if c.kind == "layer").value() for n in polygons}
                self.assertEqual(actual, {side + "." + layer for layer in layers})
                shapes = []
                for node in polygons:
                    if next(c for c in node.children if c.kind == "layer").value() != side + "." + layers[0]:
                        continue
                    pts = next(c for c in node.children if c.kind == "pts")
                    shapes.append(Polygon([(float(p.value()), float(p.value(2))) for p in pts.children]))
                shape = union_all(shapes)
                self.assertEqual(len(shape.interiors), 1)
                self.assertAlmostEqual(shape.bounds[2] - shape.bounds[0], 10, delta=.01)
                self.assertTrue(footprint_name("My Logo", self.converted.geometry, 10, side, mode).startswith("Logo_My_Logo_10x5mm_"))

    def test_create_add_without_rendering_and_preserve_modified_variants(self):
        identifier = self.create()
        family = families(self.library)[0]
        self.assertEqual(family.name, "My Logo")
        self.assertEqual(len(search_families([family], "logo brand 10 SilkS")), 1)
        path = self.library.footprints / family.variants[0].filename
        path.write_text(path.read_text()[:-2] + ' (descr "manual"))\n', encoding="utf-8")
        old = path.read_bytes()
        state = family_state(self.library, identifier)
        self.source.unlink()
        with patch("apium_lib.logo_geometry.convert_logo", side_effect=AssertionError("Unexpected render")):
            added, skipped = add_variants(self.library, identifier, [10, 20], [("F", "SilkS")], state)
        self.assertEqual((added, skipped), (1, 1))
        self.assertEqual(path.read_bytes(), old)
        self.assertTrue(families(self.library)[0].variants[0].modified or families(self.library)[0].variants[1].modified)
        validate_assets(self.library)

    def test_stale_review_and_name_collision_do_not_write(self):
        identifier = self.create()
        state = family_state(self.library, identifier)
        add_variants(self.library, identifier, [20], [("F", "SilkS")], state)
        with self.assertRaises(LogoError):
            delete_variants(self.library, identifier, state, whole_family=True)
        with self.assertRaises(LogoError):
            self.create()

    def test_delete_variants_retains_family_and_whole_delete_removes_assets(self):
        identifier = self.create()
        family = families(self.library)[0]
        delete_variants(self.library, identifier, family_state(self.library, identifier), [family.variants[0].id])
        self.assertEqual(len(families(self.library)[0].variants), 0)
        delete_variants(self.library, identifier, family_state(self.library, identifier), whole_family=True)
        self.assertEqual(families(self.library), [])
        self.assertEqual(list(self.library.footprints.glob("*.kicad_mod")), [])

    def test_presets_are_library_scoped_and_stale_safe(self):
        self.assertEqual(load_presets(self.library), list(DEFAULT_SIZES))
        save_presets(self.library, [5, 10, 10, 20], None)
        self.assertEqual(load_presets(self.library), [5, 10, 20])
        with self.assertRaises(LogoError):
            save_presets(self.library, [30], None)

    def test_ordinary_edit_does_not_copy_or_hash_logo_sources(self):
        identifier = self.create()
        source = self.library.logo_assets / identifier / "source.svg"
        import shutil
        with patch("apium_lib.library_transactions.file_hash", wraps=file_hash) as hashes, \
             patch("apium_lib.library_transactions.shutil.copy2", wraps=shutil.copy2) as copies, \
             config.library_scope(self.library):
            self.assertTrue(update_symbol_properties(self.library.symbols, "P", {"Value": "changed"}))
        self.assertNotIn(source, [call.args[0] for call in hashes.call_args_list])
        self.assertNotIn(source, [call.args[0] for call in copies.call_args_list])

    def test_git_import_is_one_commit_and_commit_failure_restores_all(self):
        self.library = GitService(replace(self.library, git=config.GitSettings(
            enabled=True, author_name="Test", author_email="test@example.com", sync_mode="manual"))).configure()
        service = GitService(self.library)
        count = int(service.backend.run(self.library.root, "rev-list", "--count", "HEAD").text)
        identifier = self.create(sizes=[5, 10])
        self.assertEqual(int(service.backend.run(self.library.root, "rev-list", "--count", "HEAD").text), count + 1)
        service.backend.clean(self.library.root)
        with patch("apium_lib.git_service.GitService.commit", side_effect=RuntimeError("failure")):
            with self.assertRaises(RuntimeError):
                add_variants(self.library, identifier, [20], [("B", "CuMask")], family_state(self.library, identifier))
        service.backend.clean(self.library.root)
        self.assertEqual(len(families(self.library)[0].variants), 2)
        self.assertFalse((state_dir(self.library) / "transaction.json").exists())

    def test_symbol_references_block_logo_deletion_and_part_removal_preserves_logo(self):
        identifier = self.create()
        family = families(self.library)[0]
        reference = self.library.footprint_name + ":" + Path(family.variants[0].filename).stem
        with config.library_scope(self.library):
            update_symbol_properties(self.library.symbols, "P", {"Footprint": reference})
        with self.assertRaises(LogoError):
            delete_variants(self.library, identifier, family_state(self.library, identifier), whole_family=True)
        with config.library_scope(self.library):
            self.assertTrue(remove_part({"name": "P", "properties": {"Footprint": reference}}))
        self.assertTrue((self.library.footprints / family.variants[0].filename).exists())

    def test_two_client_size_additions_merge_and_family_deletion_requires_review(self):
        from apium_lib.sync_service import SyncCoordinator
        self.library = GitService(replace(self.library, git=config.GitSettings(
            enabled=True, author_name="Test", author_email="test@example.com", sync_mode="manual"))).configure()
        identifier = self.create()
        backend = GitService(self.library).backend
        remote = self.base / "remote.git"
        backend.run(self.base, "init", "--bare", remote)
        backend.run(self.library.root, "remote", "add", "origin", remote)
        backend.run(self.library.root, "push", "-u", "origin", self.library.git.branch)
        second_root = self.base / "second"
        backend.run(self.base, "clone", remote, second_root)
        second = GitService(replace(config.LibraryPaths.discover(second_root), git=self.library.git)).configure()
        backend.run(second.root, "config", "core.autocrlf", "true")
        add_variants(self.library, identifier, [15], [("F", "SilkS")], family_state(self.library, identifier))
        add_variants(second, identifier, [20], [("B", "CuMask")], family_state(second, identifier))
        SyncCoordinator(second).sync(True)
        self.assertEqual(SyncCoordinator(self.library).sync(True)["state"], "current")
        self.assertEqual(len(families(self.library)[0].variants), 3)
        SyncCoordinator(second).sync(False)
        delete_variants(self.library, identifier, family_state(self.library, identifier), whole_family=True)
        add_variants(second, identifier, [30], [("F", "Mask")], family_state(second, identifier))
        SyncCoordinator(second).sync(True)
        coordinator = SyncCoordinator(self.library)
        result = coordinator.sync(False)
        self.assertEqual(result["state"], "conflicts")
        conflict = next(c for c in result["conflicts"] if c["field"] == "Logo family changes")
        result = coordinator.sync(False, {conflict["id"]: "remote"})
        self.assertEqual(result["state"], "current")
        self.assertEqual(len(families(self.library)[0].variants), 4)
        validate_assets(self.library)

    def test_logo_hashes_survive_autocrlf_clone(self):
        self.library = GitService(replace(self.library, git=config.GitSettings(
            enabled=True, author_name="Test", author_email="test@example.com", sync_mode="manual"))).configure()
        identifier = self.create()
        backend = GitService(self.library).backend
        clone = self.base / "crlf-clone"
        backend.run(self.base, "-c", "core.autocrlf=true", "clone", self.library.root, clone)
        library = config.LibraryPaths.discover(clone)
        validate_assets(library)
        family = families(library)[0]
        self.assertFalse(any(v.modified for v in family.variants))
        self.assertEqual((library.logo_assets / identifier / "source.svg").read_bytes(), self.converted.source)

    def configure_allowlist_library(self):
        (self.library.root / ".gitignore").write_text(
            "*\n!.gitignore\n!Test.kicad_sym\n!Test.pretty\n!Test.pretty/*.kicad_mod\n"
            "!assets\n!assets/*.png\n!assets/*.svg\n", encoding="utf-8")
        self.library = GitService(replace(self.library, git=config.GitSettings(
            enabled=True, author_name="Test", author_email="test@example.com", sync_mode="manual"))).configure()
        return GitService(self.library).backend

    def test_allowlist_import_is_portable_after_clone_without_machine_settings(self):
        backend = self.configure_allowlist_library()
        before = int(backend.run(self.library.root, "rev-list", "--count", "HEAD").text)
        identifier = self.create()
        self.assertEqual(int(backend.run(self.library.root, "rev-list", "--count", "HEAD").text), before + 1)
        tracked = set(backend.tracked(self.library.root))
        prefix = "assets/logos/" + identifier + "/"
        for name in ("logo.json", "source.svg", "geometry.json", "preview.png"):
            self.assertIn(prefix + name, tracked)
        self.assertTrue(any(path.startswith(prefix + "variants/") for path in tracked))
        self.assertIn("assets/logos/presets.json", tracked)
        self.assertIn(".gitattributes", tracked)
        clone = self.base / "Another computer" / "Übertragene Bibliothek"
        backend.run(self.base, "-c", "core.autocrlf=true", "clone", self.library.root, clone)
        # The old working tree and the external import image are unavailable.
        self.assertTrue(self.library.root.resolve().is_relative_to(self.base.resolve()))
        self.library.root.rename(self.base / "old-machine-unavailable")
        self.source.unlink()
        with patch("apium_lib.config.SettingsStore.load", side_effect=AssertionError("Machine settings used")), \
             patch("apium_lib.logo_geometry.convert_logo", side_effect=AssertionError("Source rerendered")):
            library = config.LibraryPaths.discover(clone)
            validate_assets(library)
            added, skipped = add_variants(library, identifier, [15], [("B", "CuMask")], family_state(library, identifier))
        self.assertEqual((added, skipped), (1, 0))
        self.assertEqual(len(families(library)[0].variants), 2)
        self.assertFalse(any(variant.modified for variant in families(library)[0].variants))
        for path in library.logo_assets.rglob("*.json"):
            self.assertNotIn(str(self.base), path.read_text(encoding="utf-8"))

    def test_presets_under_allowlist_are_committed_without_a_logo_family(self):
        backend = self.configure_allowlist_library()
        save_presets(self.library, [4, 8, 12], None)
        self.assertIn("assets/logos/presets.json", backend.tracked(self.library.root))
        self.assertEqual(load_presets(self.library), [4, 8, 12])
        self.assertEqual(families(self.library), [])
        backend.clean(self.library.root)

    def test_failed_import_rolls_back_ignore_rules_and_logo_assets(self):
        self.configure_allowlist_library()
        before = (self.library.root / ".gitignore").read_bytes()
        with patch("apium_lib.git_service.GitService.commit", side_effect=RuntimeError("failure")):
            with self.assertRaises(RuntimeError):
                self.create()
        self.assertEqual((self.library.root / ".gitignore").read_bytes(), before)
        self.assertFalse((self.library.root / ".gitattributes").exists())
        self.assertEqual(families(self.library), [])
        GitService(self.library).backend.clean(self.library.root)

    def test_native_kicad_export_10(self):
        self.native_export("10.0")

    def test_native_kicad_export_9(self):
        self.native_export("9.0")

    def native_export(self, version):
        import subprocess
        configured = os.environ.get("KICAD_CLI_" + version.split(".")[0])
        cli = Path(configured) if configured else Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "KiCad" / version / "bin/kicad-cli.exe"
        if not cli.exists():
            self.skipTest("KiCad " + version + " is not installed")
        self.create(modes=[(s, m) for s in ("F", "B") for m in MODES])
        output = self.base / "svg"
        output.mkdir()
        result = subprocess.run([str(cli), "fp", "export", "svg", "--output", str(output), "--layers",
                                 "F.SilkS,B.SilkS,F.Cu,B.Cu,F.Mask,B.Mask", str(self.library.footprints)],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        exported = list(output.rglob("*.svg"))
        self.assertEqual(len(exported), 8, result.stdout + result.stderr)
        self.assertTrue(all("<path" in p.read_text(encoding="utf-8") for p in exported))

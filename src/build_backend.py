"""Keep setuptools metadata inside build, including isolated installations."""
from pathlib import Path
import setuptools
from setuptools import build_meta
from setuptools.command.egg_info import egg_info, manifest_maker
from setuptools.command.sdist import sdist


class SourceDistribution(build_meta.Distribution):
    def parse_config_files(self, filenames=None, ignore_option_errors=False):
        files = list(self.find_config_files() if filenames is None else filenames)
        for name in ("src/setup.cfg", "pyproject.toml"):
            if name not in files:
                files.append(name)
        super().parse_config_files(files, ignore_option_errors)


class SourceEggInfo(egg_info):
    def find_sources(self):
        maker = manifest_maker(self.distribution)
        maker.template = "src/MANIFEST.in"
        maker.ignore_egg_info_dir = self.ignore_egg_info_in_manifest
        maker.manifest = str(Path(self.egg_info) / "SOURCES.txt")
        maker.run()
        self.filelist = maker.filelist


class SourceSDist(sdist):
    def make_release_tree(self, base_dir, files):
        super().make_release_tree(base_dir, files)
        # Setuptools generates version settings at the root of each archive.
        # Retain those settings in the relocated configuration instead.
        generated = Path(base_dir) / "setup.cfg"
        target = Path(base_dir) / "src" / "setup.cfg"
        if generated.exists():
            self.get_finalized_command("egg_info").save_version_info(str(target))
            generated.unlink()


class SourceBackend(build_meta._BuildMetaBackend):
    def run_setup(self, setup_script="setup.py"):
        setuptools.setup(distclass=SourceDistribution,
                         cmdclass={"egg_info": SourceEggInfo, "sdist": SourceSDist})


backend = SourceBackend()


def _hook(name):
    def run(*args, **kwargs):
        (Path(__file__).resolve().parents[1] / "build" / "metadata").mkdir(parents=True, exist_ok=True)
        return getattr(backend, name)(*args, **kwargs)
    return run


get_requires_for_build_wheel = _hook("get_requires_for_build_wheel")
get_requires_for_build_sdist = _hook("get_requires_for_build_sdist")
get_requires_for_build_editable = _hook("get_requires_for_build_editable")
prepare_metadata_for_build_wheel = _hook("prepare_metadata_for_build_wheel")
prepare_metadata_for_build_editable = _hook("prepare_metadata_for_build_editable")
build_wheel = _hook("build_wheel")
build_sdist = _hook("build_sdist")
build_editable = _hook("build_editable")

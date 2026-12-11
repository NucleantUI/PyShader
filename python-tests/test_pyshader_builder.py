"""The PEP 517 backend, on small projects in a temporary folder.

Needs ``src/pyshader_builder/pyshader.wasm`` (``uv run scripts/build_wasm.py``):
``uv run --group test pytest python-tests``.
"""

from __future__ import annotations

import base64
import hashlib
import tarfile
import textwrap
import zipfile
from pathlib import Path

import pytest

import pyshader_builder as backend
from pyshader_builder import _compiler, _config

GLOW = """\
def main(uv: float2, time: float) -> float4:
    d = length(uv - 0.5)
    return float4(float3(0.2, 0.5, 1.0) * (0.05 / d) * (0.75 + 0.25 * sin(time)), 1.0)
"""

PALETTE = """\
def ramp(t: float) -> float3:
    return mix(float3(0.1, 0.0, 0.3), float3(1.0, 0.7, 0.2), t)
"""

TINTED = """\
from palette import ramp


def main(uv: float2) -> float4:
    return float4(ramp(uv.x), 1.0)
"""

PYPROJECT = """\
[project]
name = "glow-app"
version = "1.2.0"
description = "A glowing widget"
readme = "README.md"
requires-python = ">=3.13"
license = "MIT"
authors = [{ name = "Ada", email = "ada@example.com" }]
dependencies = ["kivy>=2.3"]

[project.optional-dependencies]
dev = ["pytest; python_version >= '3.13'"]

[project.scripts]
glow = "glow_app.main:run"

[build-system]
requires = ["pyshader"]
build-backend = "pyshader_builder"
"""

pytestmark = pytest.mark.skipif(
    not (Path(backend.__file__).with_name("pyshader.wasm")).is_file(),
    reason="pyshader.wasm is not built (uv run scripts/build_wasm.py)",
)


def make_project(root: Path, shaders: str, files: dict[str, str] | None = None) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "pyproject.toml").write_text(PYPROJECT + "\n" + textwrap.dedent(shaders))
    (root / "README.md").write_text("# Glow\n")
    package = root / "src" / "glow_app"
    (package / "shaders").mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "main.py").write_text("def run():\n    pass\n")
    (package / "shaders" / "glow.py").write_text(GLOW)
    for name, text in (files or {}).items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


SHADERS = """\
[tool.pyshader.glow]
source = "src/glow_app/shaders/glow.py"
output = "src/glow_app/shaders/glow"
target = "compute"
format = "gles2"

[tool.pyshader.tinted]
source = "shaders/tinted.py"
output = "src/glow_app/shaders/tinted.spv"
target = "compute"
"""


@pytest.fixture
def project(tmp_path, monkeypatch) -> Path:
    root = make_project(tmp_path / "glow-app", SHADERS, {"shaders/tinted.py": TINTED, "shaders/palette.py": PALETTE})
    monkeypatch.chdir(root)
    return root


def test_wheel_holds_the_compiled_shaders(project, tmp_path):
    out = tmp_path / "dist"
    out.mkdir()
    name = backend.build_wheel(str(out))
    assert name == "glow_app-1.2.0-py3-none-any.whl"
    with zipfile.ZipFile(out / name) as wheel:
        names = set(wheel.namelist())
        assert {"glow_app/__init__.py", "glow_app/main.py", "glow_app/shaders/glow.py",
                "glow_app/shaders/glow.vert", "glow_app/shaders/glow.frag", "glow_app/shaders/tinted.spv"} <= names
        vertex = wheel.read("glow_app/shaders/glow.vert").decode()
        fragment = wheel.read("glow_app/shaders/glow.frag").decode()
        assert "vertex stage" in vertex.splitlines()[0]
        assert "gl_Position = vec4(a_position.xy, 0.0, 1.0);" in vertex
        assert "gl_FragColor = py_main(v_uv, time);" in fragment
        spirv = wheel.read("glow_app/shaders/tinted.spv")
        assert spirv[:4] == bytes.fromhex("03022307")   # the SPIR-V magic, little-endian
        metadata = wheel.read("glow_app-1.2.0.dist-info/METADATA").decode()
        for line in ["Metadata-Version: 2.4", "Name: glow-app", "Version: 1.2.0", "Summary: A glowing widget",
                     "Requires-Python: >=3.13", "License-Expression: MIT", "Author-email: Ada <ada@example.com>",
                     "Requires-Dist: kivy>=2.3", "Provides-Extra: dev",
                     "Requires-Dist: pytest; (python_version >= '3.13') and extra == \"dev\"",
                     "Description-Content-Type: text/markdown"]:
            assert line in metadata.splitlines(), line
        assert metadata.endswith("# Glow\n")
        assert wheel.read("glow_app-1.2.0.dist-info/entry_points.txt").decode() == "[console_scripts]\nglow = glow_app.main:run\n\n"
        assert "Tag: py3-none-any" in wheel.read("glow_app-1.2.0.dist-info/WHEEL").decode()
        # Every file is in RECORD with its hash.
        record = dict(line.split(",", 1) for line in wheel.read("glow_app-1.2.0.dist-info/RECORD").decode().splitlines())
        for entry in names - {"glow_app-1.2.0.dist-info/RECORD"}:
            digest = base64.urlsafe_b64encode(hashlib.sha256(wheel.read(entry)).digest()).rstrip(b"=").decode()
            assert record[entry].startswith(f"sha256={digest},"), entry


def test_editable_writes_the_shaders_into_the_tree(project, tmp_path):
    out = tmp_path / "dist"
    out.mkdir()
    name = backend.build_editable(str(out))
    assert "fragment stage" in (project / "src/glow_app/shaders/glow.frag").read_text().splitlines()[0]
    assert (project / "src/glow_app/shaders/glow.vert").is_file()
    assert (project / "src/glow_app/shaders/tinted.spv").is_file()
    with zipfile.ZipFile(out / name) as wheel:
        pth = wheel.read("__editable__.glow_app-1.2.0.pth").decode()
    assert pth.strip() == str((project / "src").resolve())
    # A wheel built afterwards holds the fresh shader once, not the copy in the tree too.
    (project / "src/glow_app/shaders/glow.frag").write_text("stale")
    with zipfile.ZipFile(out / backend.build_wheel(str(out))) as wheel:
        assert wheel.namelist().count("glow_app/shaders/glow.frag") == 1
        assert wheel.read("glow_app/shaders/glow.frag").decode() != "stale"


def test_sdist_carries_sources_not_shader_outputs(project, tmp_path):
    out = tmp_path / "dist"
    out.mkdir()
    (project / "src/glow_app/shaders/glow.vert").write_text("built earlier")
    (project / "src/glow_app/shaders/glow.frag").write_text("built earlier")
    name = backend.build_sdist(str(out))
    assert name == "glow_app-1.2.0.tar.gz"
    with tarfile.open(out / name) as tar:
        names = set(tar.getnames())
    assert {"glow_app-1.2.0/pyproject.toml", "glow_app-1.2.0/PKG-INFO", "glow_app-1.2.0/shaders/tinted.py",
            "glow_app-1.2.0/shaders/palette.py", "glow_app-1.2.0/src/glow_app/shaders/glow.py"} <= names
    assert not names & {"glow_app-1.2.0/src/glow_app/shaders/glow.vert", "glow_app-1.2.0/src/glow_app/shaders/glow.frag"}


def test_what_opengl_es_2_cannot_do_stops_the_build_at_its_line(tmp_path, monkeypatch):
    root = make_project(tmp_path / "p", SHADERS.split("[tool.pyshader.tinted]")[0])
    (root / "src/glow_app/shaders/glow.py").write_text(
        "def main(uv: float2) -> float4:\n    k = int(uv.x * 8.0) & 3\n    return float4(float(k))\n"
    )
    monkeypatch.chdir(root)
    with pytest.raises(backend.ShaderBuildError) as raised:
        backend.build_wheel(str(tmp_path))
    message = str(raised.value)
    assert message.startswith("src/glow_app/shaders/glow.py:2: error: a bitwise operation has no OpenGL ES 2 form\n")
    assert "\n    k = int(uv.x * 8.0) & 3\n" in message
    assert 'in [glow] of pyproject.toml [tool.pyshader], target = "compute", format = "gles2"' in message


def test_the_same_shader_compiles_to_spirv(tmp_path, monkeypatch):
    shaders = SHADERS.split("[tool.pyshader.tinted]")[0].replace('format = "gles2"', 'format = "spirv"').replace('shaders/glow"', 'shaders/glow.spv"')
    root = make_project(tmp_path / "p", shaders)
    (root / "src/glow_app/shaders/glow.py").write_text(
        "def main(uv: float2) -> float4:\n    k = int(uv.x * 8.0) & 3\n    return float4(float(k))\n"
    )
    monkeypatch.chdir(root)
    with zipfile.ZipFile(tmp_path / backend.build_wheel(str(tmp_path))) as wheel:
        assert wheel.read("glow_app/shaders/glow.spv")[:4] == bytes.fromhex("03022307")


FADE = """\
from pyshader import *


def main(uv: float2, t: float, tex_in: Texture, tex_out: Texture) -> float4:
    return mix(tex_out(uv), tex_in(uv), t)
"""

FADE_SHADERS = """\
[tool.pyshader.fade]
source = "src/glow_app/transitions/fade.py"
output = "src/glow_app/transitions/fade"
target = "compute"
format = "gles2"
arguments = ["t:float"]
"""


def test_texture_parameters_are_the_textures(tmp_path, monkeypatch):
    """Issue #11: a Kivy ShaderTransition's `tex_in` and `tex_out`, sampled as stored."""
    root = make_project(tmp_path / "p", FADE_SHADERS, {"src/glow_app/transitions/fade.py": FADE})
    monkeypatch.chdir(root)
    with zipfile.ZipFile(tmp_path / backend.build_wheel(str(tmp_path))) as wheel:
        fragment = wheel.read("glow_app/transitions/fade.frag").decode()
    for declaration in ("uniform float t;", "uniform sampler2D tex_in;", "uniform sampler2D tex_out;"):
        assert declaration in fragment
    assert "texture2D(tex_in, uv)" in fragment
    assert "1.0 - " not in fragment


def test_textures_top_down_flips_them(tmp_path, monkeypatch):
    shaders = FADE_SHADERS + "textures-top-down = true\n"
    root = make_project(tmp_path / "p", shaders, {"src/glow_app/transitions/fade.py": FADE})
    monkeypatch.chdir(root)
    with zipfile.ZipFile(tmp_path / backend.build_wheel(str(tmp_path))) as wheel:
        fragment = wheel.read("glow_app/transitions/fade.frag").decode()
    assert "1.0 - " in fragment


def test_pyshader_toml_is_read_like_the_swiftpm_plugins_read_it(tmp_path, monkeypatch):
    root = make_project(tmp_path / "p", "")
    (root / "pyshader.toml").write_text(
        '[glow]\nsource = "src/glow_app/shaders/glow.py"\noutput = "src/glow_app/shaders/glow.glsl"\n'
        'target = "compute"\nformat = "gles2"\n'
    )
    monkeypatch.chdir(root)
    with zipfile.ZipFile(tmp_path / backend.build_wheel(str(tmp_path))) as wheel:
        assert {"glow_app/shaders/glow.vert", "glow_app/shaders/glow.frag"} <= set(wheel.namelist())


def test_the_names_and_layout_are_options(tmp_path, monkeypatch):
    """Both stages in one file, under the names the program they are linked into uses."""
    shaders = """\
[tool.pyshader.glow]
source = "src/glow_app/shaders/glow.py"
output = "src/glow_app/shaders/glow.glsl"
target = "compute"
format = "gles2"
single-file = true
position-attribute = "vPosition"
texcoord-attribute = "vTexCoords0"
uv-varying = "tex_coord0"
position-matrices = ["projection_mat", "modelview_mat"]
"""
    root = make_project(tmp_path / "p", shaders)
    monkeypatch.chdir(root)
    with zipfile.ZipFile(tmp_path / backend.build_wheel(str(tmp_path))) as wheel:
        assert "glow_app/shaders/glow.vert" not in wheel.namelist()
        glsl = wheel.read("glow_app/shaders/glow.glsl").decode()
    assert glsl.startswith("---VERTEX SHADER---\n")
    vertex, fragment = glsl.split("---FRAGMENT SHADER---")
    assert "tex_coord0 = vTexCoords0;" in vertex
    assert "gl_Position = projection_mat * modelview_mat * vec4(vPosition.xy, 0.0, 1.0);" in vertex
    assert "gl_FragColor = py_main(tex_coord0, time);" in fragment


def test_modules_from_a_site_packages_declaring_them(tmp_path, monkeypatch):
    site = tmp_path / "site"
    (site / "shaderlib").mkdir(parents=True)
    (site / "shaderlib" / "__init__.py").write_text("")
    (site / "shaderlib" / "palette.py").write_text(PALETTE)
    (site / "shaderlib-1.0.dist-info").mkdir()
    (site / "shaderlib-1.0.dist-info" / "entry_points.txt").write_text("[pyshader.modules]\nshaderlib = shaderlib\n")
    (site / "undeclared.py").write_text(PALETTE)
    shaders = f'[tool.pyshader]\nsite-packages = "{site}"\n\n' + SHADERS.split("[tool.pyshader.tinted]")[0]
    root = make_project(tmp_path / "p", shaders)
    (root / "src/glow_app/shaders/glow.py").write_text(TINTED.replace("from palette", "from shaderlib.palette"))
    monkeypatch.chdir(root)
    with zipfile.ZipFile(tmp_path / backend.build_wheel(str(tmp_path))) as wheel:
        assert "palette_ramp(" in wheel.read("glow_app/shaders/glow.frag").decode().replace("shaderlib_", "")
    # Only declared packages are importable from a site-packages folder.
    (root / "src/glow_app/shaders/glow.py").write_text(TINTED.replace("from palette", "from undeclared"))
    with pytest.raises(backend.ShaderBuildError, match="undeclared"):
        backend.build_wheel(str(tmp_path))


def test_modules_installed_under_pyshader(tmp_path, monkeypatch):
    # A library installed as `pyshader/stdlib/`, next to the pyshader stubs,
    # declaring `pyshader.stdlib`: its modules are imported like any other.
    site = tmp_path / "site"
    (site / "pyshader" / "stdlib" / "fragment").mkdir(parents=True)
    (site / "pyshader" / "__init__.py").write_text("# the stubs, never read\nthis is not a shader\n")
    (site / "pyshader" / "stdlib" / "__init__.py").write_text("")
    (site / "pyshader" / "stdlib" / "fragment" / "__init__.py").write_text("")
    (site / "pyshader" / "stdlib" / "fragment" / "palette.py").write_text(PALETTE)
    (site / "pyshader_stdlib-0.1.0.dist-info").mkdir()
    (site / "pyshader_stdlib-0.1.0.dist-info" / "entry_points.txt").write_text(
        "[pyshader.modules]\nstdlib = pyshader.stdlib\n")
    shaders = f'[tool.pyshader]\nsite-packages = "{site}"\n\n' + SHADERS.split("[tool.pyshader.tinted]")[0]
    root = make_project(tmp_path / "p", shaders)
    (root / "src/glow_app/shaders/glow.py").write_text(
        TINTED.replace("from palette", "from pyshader.stdlib.fragment.palette"))
    monkeypatch.chdir(root)
    with zipfile.ZipFile(tmp_path / backend.build_wheel(str(tmp_path))) as wheel:
        assert "ramp(" in wheel.read("glow_app/shaders/glow.frag").decode()


def test_an_output_outside_the_packages_is_refused(tmp_path, monkeypatch):
    root = make_project(tmp_path / "p", SHADERS.split("[tool.pyshader.tinted]")[0].replace('output = "src/glow_app/shaders/glow"', 'output = "glow"'))
    monkeypatch.chdir(root)
    with pytest.raises(backend.ShaderBuildError, match="outside the wheel's packages"):
        backend.build_wheel(str(tmp_path))


def test_configuration_mistakes():
    def error(table: dict) -> str:
        with pytest.raises(_config.ConfigError) as raised:
            _config.parse(table, "pyshader.toml")
        return str(raised.value)

    assert "no sections" in error({})
    assert "needs `source" in error({"a": {"output": "a.spv"}})
    assert "`format` is one of spirv, gles2" in error({"a": {"source": "a.py", "format": "glsl"}})
    assert "`target` is one of" in error({"a": {"source": "a.py", "target": "vertex"}})
    assert "unknown key `soruce`" in error({"a": {"source": "a.py", "soruce": "b.py"}})
    assert "spirv-opt" in error({"a": {"source": "a.py", "optimize": ["-O"]}})
    assert "two sections write" in error({"a": {"source": "a.py", "output": "x"}, "b": {"source": "b.py", "output": "x"}})
    assert 'applies to `format = "gles2"`' in error({"a": {"source": "a.py", "uv-varying": "v"}})
    assert "array of uniform names" in error({"a": {"source": "a.py", "format": "gles2", "position-matrices": "m"}})
    assert "`position-size` is 2, 3 or 4" in error({"a": {"source": "a.py", "format": "gles2", "position-size": 5}})
    assert "kind one of float" in error({"a": {"source": "a.py", "format": "gles2", "attributes": ["n:vec3"]}})
    assert "must be a GLSL name" in error({"a": {"source": "a.py", "format": "gles2", "uv-varying": "two words"}})
    assert "two sections write `x.vert`" in error({"a": {"source": "a.py", "format": "gles2", "output": "x.glsl"},
                                                   "b": {"source": "b.py", "format": "gles2", "output": "x.frag"}})
    config = _config.parse({"a": {"source": "a.py", "format": "gles2", "content-top-down": True, "arguments": ["g:float"]}}, "x")
    assert config.sections[0].outputs() == ("a.vert", "a.frag")
    assert config.sections[0].options() == "target=fragment format=gles2 content-top-down=1 arg=g:float file=a.py"
    config = _config.parse({"a": {"source": "a.py", "format": "gles2", "single-file": True, "content-sampler": "texture0",
                                  "position-matrices": ["p", "m"], "uv-top-down": True, "position-size": 3,
                                  "attributes": ["n:float3"]}}, "x")
    assert config.sections[0].outputs() == ("a.glsl",)
    assert config.sections[0].options() == (
        "target=fragment format=gles2 single-file=1 uv-top-down=1 content-sampler=texture0 "
        "position-matrix=p position-matrix=m position-size=3 attribute=n:float3 file=a.py"
    )


def test_globals_are_what_every_section_starts_from():
    config = _config.parse({
        "blur": {"source": "blur.py", "content": True, "content-sampler": "texture0"},
        "globals": {"format": "gles2", "single-file": True, "target": "compute", "uv-varying": "tex_coord0",
                    "position-matrices": ["projection_mat", "modelview_mat"], "arguments": ["t:float"]},
        "toggle": {"source": "toggle.py", "uv-top-down": True, "position-matrices": [], "arguments": ["tint:float4"]},
        "vk": {"source": "vk.py", "format": "spirv"},
    }, "x")
    assert [s.name for s in config.sections] == ["blur", "toggle", "vk"]
    assert [s.outputs() for s in config.sections] == [("blur.glsl",), ("toggle.glsl",), ("vk.spv",)]
    assert [s.options() for s in config.sections] == [
        "target=compute format=gles2 content=1 arg=t:float single-file=1 uv-varying=tex_coord0 "
        "content-sampler=texture0 position-matrix=projection_mat position-matrix=modelview_mat file=blur.py",
        "target=compute format=gles2 arg=tint:float4 single-file=1 uv-top-down=1 uv-varying=tex_coord0 file=toggle.py",
        # The gles2 globals are not a spirv section's.
        "target=compute format=spirv arg=t:float file=vk.py",
    ]
    # `optimize` from globals is left out of a gles2 section.
    config = _config.parse({"globals": {"optimize": ["-O"]}, "es": {"source": "es.py", "format": "gles2"}}, "x")
    assert config.sections[0].options() == "target=fragment format=gles2 file=es.py"


def test_globals_mistakes():
    def error(table: dict) -> str:
        with pytest.raises(_config.ConfigError) as raised:
            _config.parse(table, "pyshader.toml")
        return str(raised.value)

    a = {"a": {"source": "a.py"}}
    assert "no sections" in error({"globals": {"format": "gles2"}})
    assert "`globals` must be a table" in error({"globals": "gles2", **a})
    assert "[globals] `source` is set in each shader's own section" in error({"globals": {"source": "a.py"}, **a})
    assert "[globals] `output` is set in each shader's own section" in error({"globals": {"output": "a.spv"}, **a})
    assert "[globals] unknown key `soruce`" in error({"globals": {"soruce": "b.py"}, **a})
    # A bad value from globals is reported where it is, not in the section using it.
    assert "[globals] `target` is one of" in error({"globals": {"target": "vertex"}, **a})
    assert "[globals] `uv-varying` must be a GLSL name" in error({"globals": {"format": "gles2", "uv-varying": "two words"}, **a})
    assert "[globals] `optimize` runs spirv-opt" in error({"globals": {"optimize": ["-O"]}, **a})
    assert "[a] `uv-varying` applies to" in error({"globals": {"target": "compute"}, "a": {"source": "a.py", "uv-varying": "v"}})


def test_globals_in_pyproject(tmp_path, monkeypatch):
    shaders = """\
[tool.pyshader.globals]
target = "compute"
format = "gles2"
single-file = true
uv-varying = "tex_coord0"

[tool.pyshader.glow]
source = "src/glow_app/shaders/glow.py"
output = "src/glow_app/shaders/glow.glsl"
"""
    root = make_project(tmp_path / "p", shaders)
    monkeypatch.chdir(root)
    with zipfile.ZipFile(tmp_path / backend.build_wheel(str(tmp_path))) as wheel:
        glsl = wheel.read("glow_app/shaders/glow.glsl").decode()
    assert "gl_FragColor = py_main(tex_coord0, time);" in glsl


def test_both_configurations_at_once_is_an_error(tmp_path):
    (tmp_path / "pyshader.toml").write_text('[a]\nsource = "a.py"\n')
    with pytest.raises(_config.ConfigError, match="keep one"):
        _config.load(tmp_path, {"tool": {"pyshader": {"b": {"source": "b.py"}}}})


def test_compile_errors_carry_their_line_and_module():
    assert _compiler.CompileError.parse("line 4: bad") == _compiler.CompileError("bad", 4, None)
    assert _compiler.CompileError.parse("noise.py, line 3: worse") == _compiler.CompileError("worse", 3, "noise.py")
    assert _compiler.CompileError.parse("no line") == _compiler.CompileError("no line")

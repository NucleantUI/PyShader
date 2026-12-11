# PyShader

Shaders in Python syntax, compiled straight to SPIR-V. No GLSL in between.

```py
from pyshader import *

def main(uv: float2, time: float) -> float4:
    color = float4(1, 0, 0, 1)
    color.rgb *= 0.5 + 0.5 * sin(time)
    color.r = color.r / 2
    return color
```

`main` runs once per pixel and returns its colour. It takes what it needs by
parameter name — `uv`, `frag_coord`, `time`, `resolution`, `mouse`, … — and
the compiler wires those up. `from pyshader import *` is for the editor
(completion, type errors); the compiler ignores it.

## The language

### Types

Metal's spelling: `float`, `half`, `int`, `uint`, `short`, `ushort`, `bool`,
each as `float2` `float3` `float4` … and matrices `float2x2` … `float4x4`.
Type names are constructors.

```py
a = float4(1, 0, 0, 1)      # ints convert
b = float3(uv, 1.0)         # vector + scalar flatten in order
c = float2(0.5)             # splat
d = float3(a)               # truncate
i = int(uv.x * 10.0)        # explicit conversion; float -> int is never implicit
h = half3(b)                # 16-bit
m = float3x3(c0, c1, c2)    # columns; float3x3() is identity, float3x3(2.0) diagonal
```

A variable's type is fixed by its first assignment, or by an annotation:

```py
n: float3                   # declared, assigned later
k: float = 2                # 2 becomes 2.0
```

### Swizzles

`.xyzw` and `.rgba`, read or write, 1 to 4 letters.

```py
p = uv.yx
color.rgb *= 0.5
color.a = 1.0
v[0] = 1.0                  # indexing works too, negative indices wrap
x, y = uv                   # unpack
```

### Operators — Python semantics

```py
7 / 2        # 3.5, always true division
-7 // 2      # -4, floored
-7 % 3       # 2, sign of the divisor
2 ** 3       # 8.0
v * 2.0      # scalars broadcast against vectors
m * v        # matrix * vector; v * m; m * m; m @ v is the same
a @ b        # on two vectors: dot product
uv > 0.5     # component-wise -> bool2; any() / all() to reduce
x if c else y
a < b < c    # chained
h ^ (h >> 13)  # bit ops on ints
```

`int + float -> float`, `half + float -> float`, an int literal next to a
`uint` becomes `uint`. Mixed vector sizes are an error.

### Functions

Global `def`s with annotated parameters. Several results come back as a tuple.

```py
def palette(t: float) -> float3:
    return 0.5 + 0.5 * cos(6.28318 * (t + float3(0.0, 0.33, 0.67)))

def box(ro: float3, rd: float3) -> tuple[float, float3]:
    ...
    return t, normal

t, n = box(ro, rd)
```

Lambdas bound at module level are instantiated per argument type:

```py
sq = lambda x: x * x
sq(uv.x)    # float
sq(uv)      # float2
```

Module-level constants are inlined where used; one a function declares
`global` is a per-invocation variable instead:

```py
PI = 3.14159265
RED = float3(1.0, 0.0, 0.0)
NO_HIT = (False, -1.0, float3(0.0))
steps = 0

def march(p: float3) -> float:
    global steps
    steps += 1
    return length(p) - 1.0
```

No recursion (SPIR-V forbids it), no imports besides `pyshader` and
[PyShader modules](#modules), no
decorators besides the `@inline` / `@noinline` hints, no default parameter
values, and keyword arguments only when constructing a class. Classes are plain structs (see
[Vertex + fragment](#vertex--fragment)).

### Control flow

```py
if d < 0.001:
    hit = True
elif d > 20.0:
    break
else:
    t += d

for i in range(64):         # ints; range(start, stop, step) too
    ...
while x >= 0.0:             # float-stepped loops
    x -= 6.67

match band:                 # int / uint; literals, `|`, `_`
    case 0:
        color = red
    case 1 | 2:
        color = green
    case _:
        color = blue
```

`break`, `continue`, early `return` anywhere. Every path of a non-`None`
function must return.

### Lists

Fixed-size arrays from list literals. They nest (`g[i][j]`).

```py
colors = [float4(0.0)] * 3
w: list[float] = [0.13, 0.07, 0.03]
colors[i] = float4(w[i])
colors[i].rgb *= 0.5
colors[0], colors[1] = colors[1], colors[0]
len(w)
```

### Builtins

GLSL 450 names, Metal spellings accepted; ints promote, scalars broadcast:

`sin cos tan asin acos atan atan2 sinh cosh tanh radians degrees` ·
`pow exp exp2 log log2 sqrt rsqrt` ·
`abs sign floor ceil round trunc fract mod min max clamp saturate mix lerp step smoothstep fma isnan isinf` ·
`modf frexp ldexp` · `packUnorm4x8 packHalf2x16 …` and `unpack…` ·
`bitCount findLSB findMSB bitfieldExtract bitfieldInsert bitfieldReverse floatBitsToUint uintBitsToFloat …` ·
`length distance dot cross normalize reflect refract faceforward` ·
`transpose determinant inverse outerProduct` · `any all` ·
`dfdx dfdy fwidth`, their `…Fine` / `…Coarse` forms, `discard` (fragment target only) ·
`layer(uv)` (the view under a `.shader` effect) · `a(uv)` / `a_size` (a
[texture](#textures)) · `len`

The full table, with what is still to do, is in [shader-api-status.md](shader-api-status.md).
What could be added next, and the SPIR-V each item needs, is in
[expand-api.md](expand-api.md).
Types, promotion and operator rules in detail: [vector-types.md](vector-types.md).

### Entry point inputs

| parameter | type | fragment target | compute target (NucleantUI) |
|---|---|---|---|
| `uv` | `float2` | `vTexCoord` | `frag_coord / resolution`, y-up |
| `frag_coord` | `float2`/`float4` | `gl_FragCoord` | pixel centre, y-up |
| `time` `resolution` `mouse` | | push constants | `Uniforms` block |
| `time_delta` `frame` `pixel` `mouse_click` | | — | `Uniforms` / invocation id |
| `color` | `float4` | vertex colour, forwarded by a bare `return` | — |
| *ShaderArgument name* | `float`…`float4`, `FloatArray`, `Float2Array`…`Float4Array` | — | argument buffer |
| *texture name* | `Texture` | — | a sampled image at its own binding |
| *any name* | a module class | — | the class input: one std430 buffer at `inputBinding` (3), read whole |
| *any name* | `list[` a module class `]` | — | the list input: the same buffer as the class's elements, `a[i]` and `len(a)` |

### Textures

On the compute and graphics targets, a shader can sample images the host
binds by name, beside the `layer(uv)` content image. A texture is a `main`
parameter typed `Texture`, and the body uses it as a callable:

```py
def main(uv: float2, blend: float, a: Texture, b: Texture) -> float4:
    s = float2(a_size)                     # pixel size, int2
    return mix(a(uv), b(uv + float2(1.0 / s.x, 0.0)), blend)
```

`a(p)` samples at `p` in `uv` space with explicit LOD 0, like `layer(p)`, and
`a_size` is the image's size in pixels. Each `Texture` parameter is bound
from 4, in the order `main` declares them, and read y-up unless
`texturesAreTopDown` (`--textures-top-down`, `textures-top-down = true`) says
the images are stored top-down. In NucleantUI,
`Shader(fn, textures: [.init("a", renderTexture)])` and `.shader(fn, textures: …)`
bind them in that order. The fragment target has no textures.

Any function takes a texture as a parameter, as it takes the other inputs:
`def blur(t: Texture, p: float2) -> float4` samples `t(p)` and reads `t_size`
for whichever texture it is handed, and is compiled once per texture.

### Vertex + fragment

The graphics target compiles one module with two entry points. `vertex`
returns a `class` whose first field is the `float4` position (y-up clip
space, as in OpenGL — the wrapper flips it for Vulkan); every other field is
a varying, which `fragment` takes by name like any other input:

```python
class Glow:
    position: float4
    local: float2
    seed: float

def vertex(vertex_index: int, instance_index: int, touches: FloatArray) -> Glow:
    t = instance_index * 3
    corner = QUAD[vertex_index]
    return Glow(float4(float2(touches[t], touches[t + 1]) + corner * 0.25, 0.0, 1.0),
                local=corner * 0.5 + 0.5, seed=touches[t + 2])

def fragment(local: float2, seed: float, time: float) -> float4:
    return float4(float3(mod(seed + time, 1.0)), smoothstep(0.5, 0.0, distance(local, float2(0.5))))
```

There are no vertex buffers: `vertex_index` and `instance_index` are the
only vertex-stage inputs besides the uniforms (`time`, `time_delta`,
`frame`, `resolution`, `mouse`, `mouse_click`) and the arguments, which both
stages may take. The fragment stage has `uv`, `frag_coord`, `pixel` and
`front_facing` besides. A varying may shadow a built-in input (`uv` for a
quad's own coordinate is common), but not an argument; `fragment` may also
take the vertex stage's class whole (`def fragment(v: Glow)`). Classes are
plain structs — annotated fields only, constructed positionally or by
keyword, read with `v.field` — and work anywhere, not just as varyings. A
graphics module's entry points are `vertex_main` and `fragment_main`:
`vertex` and `fragment` are keywords in Metal.

### Modules

A shader can import other PyShader modules — `.py` files in the same subset.
Only what it uses is compiled in, as if written there, under the module's
qualified name (`noise.fbm`), so two modules' `hash` never clash.

```py
from noise import fbm          # an installed shader library
import palettes                # palettes.py next to the shader
from shaderlib.sdf import *    # only the names the code uses
```

Modules are found next to the shader and in a site-packages folder —
`modules:` / `--site-packages`, by default the nearest uv `.venv`'s: a library is a normal package with a
`pyproject.toml` that declares itself under the `pyshader.modules` entry
point, so `uv add pyshader-noise` is all a shader project needs. See
[Modules](https://nucleantui.github.io/PyShader/language/modules/) and
[Examples/modules/](Examples/modules/).

## Examples

- [Examples/](Examples/) — one file per feature, all validated with `spirv-val` in the tests.
- [Examples/graphics/](Examples/graphics/) — a vertex + fragment module: Baby Lights' instanced glows.
- [Examples/modules/](Examples/modules/) — a uv shader project importing a local module and a shader library.
- [Examples/precompiled/](Examples/precompiled/) — a package whose shaders the build plugin compiles from `pyshader.toml`.
- [Examples/shadertoy/](Examples/shadertoy/) — four ShaderToy shaders in GLSL
  and PyShader side by side, plus an app that runs each pair next to each
  other. [Its README](Examples/shadertoy/README.md) lists what porting needed.
- [Examples/NucleantUIExample/](Examples/NucleantUIExample/) — a
  gallery of `.py` shaders and `.py` effects in a NucleantUI window.
- [Examples/liquid_glass/](Examples/liquid_glass/) — a home screen whose
  app icons are liquid glass, each its own `.shader` effect.
- [Examples/kivy_shaders/](Examples/kivy_shaders/) — a Kivy app whose shaders
  are PyShader modules, compiled to OpenGL ES 2 by the Python build backend.

## Editor

The repo is the `pyshader` Python package ([src/pyshader/](src/pyshader/)):
typed stubs for every type and builtin, generated from the same list the
compiler implements.

```sh
uv pip install -e .               # or: uv add --editable path/to/PyShader
uv run scripts/generate_stub.py   # regenerate after changing the API
```

## Compiling

```swift
import PyShader

let shader = try PyShader.compile(source)                             // fragment, NucleantVulkan VKShader layout
let compute = try PyShader.compile(source, target: .nucleantUI)  // compute, NucleantUI Shader layout
let file = try PyShader.compile(contentsOf: url, target: .nucleantUI) // a .py file; its imports found beside it and in .venv
shader.spirv        // [UInt32] for vkCreateShaderModule
```

Or from the command line:

```sh
swift run pyshaderc shader.py -o shader.spv [--target compute --content-top-down --arg name:float4] [--site-packages dir] [--optimize -O]
```

Three targets, same Python: `.fragment(FragmentInterface)` for a fragment stage
(default: NucleantVulkan's `NucleantShader` layout), `.computeImage(ComputeImageInterface)`
for a compute stage writing a storage image (NucleantVulkan's `OGLShaderNode`,
as NucleantUI drives it), and `.graphics(GraphicsInterface)` for a
vertex + fragment pair in one module (NucleantVulkan's `VertFragShaderNode`);
`CompiledShader.vertexEntryPoint` names the second entry point. Bindings and
argument declarations are properties of the interface structs.

In NucleantUI, `ShaderFunction(pyshader: source)` goes wherever a
`ShaderFunction` goes — `Shader(...)`, `.shader(_:)`, `arguments:` — and
`VertexShaderFunction(pyshader: source)` into a `VertexShader(...)`.

Or ahead of time, from a `pyshader.toml` at the root of a package that lists
each shader and the `.spv` it becomes: `PyShaderBuildPlugin` compiles them
on every build into the target's resources, and
`swift package pyshader-compile` writes them into the package. See
[Package plugins](https://nucleantui.github.io/PyShader/compiler/plugins/).

```toml
[clouds]
source = "Shaders/clouds.py"
output = "Resources/clouds.spv"
target = "compute"
```

### OpenGL ES 2 and Python projects

The same Python compiles to OpenGL ES 2 (GLSL ES 1.00):
`PyShader.compileGLES2(...)`, `pyshaderc --format gles2`, or `format = "gles2"`
in a section. The result is a `.vert` and a `.frag`, or with `single-file` one
file holding both. The names the stages declare (attributes, varyings, the
content sampler) and the vertex stage's matrices are options, so they link
into the app's own program; Kivy's settings are in the docs. It is the
SPIR-V, written as GLSL ES 1.00 by `Spirv2GLSL`, which (with `spirv2glslc`)
translates any compiler's SPIR-V. What OpenGL ES 2 cannot express (`while`,
unsigned and bitwise integers, indices computed at run time…) is an error at
its line. See [OpenGL ES 2](https://nucleantui.github.io/PyShader/compiler/gles2/).

A Python project compiles its shaders into its wheel with the build backend
the `pyshader` package ships, `pyshader_builder`. It reads the same tables from
`[tool.pyshader]` (or a `pyshader.toml`) and runs the compiler as WebAssembly,
so no Swift toolchain is needed. See
[Python build backend](https://nucleantui.github.io/PyShader/compiler/build-backend/).

```toml
[build-system]
requires = ["pyshader"]
build-backend = "pyshader_builder"

[tool.pyshader.glow]
source = "src/myapp/shaders/glow.py"
output = "src/myapp/shaders/glow"      # glow.vert and glow.frag
target = "compute"
format = "gles2"
```

Settings several shaders share go once in `[tool.pyshader.globals]`; each
section starts from it and overrides what it sets itself.

## Decompiling

`Spirv2PyShader` goes the other way: a SPIR-V fragment stage back to
PyShader source. It is how a GLSL shader becomes a PyShader one without
porting it by hand — compile the GLSL with `glslangValidator` against the
same interface, decompile, tidy up. For ShaderToy code the docs do it in
the browser: [GLSL to PyShader](https://nucleantui.github.io/PyShader/convert/).

```sh
swift run spirv2py shader.spv -o shader.py [--rename iTime=time]...
swift run spirv2py shader.spv --shadertoy   # compiled with ShaderToy.wrap: the compute target's names
```

```swift
import Spirv2PyShader

let py = try Spirv2PyShader.decompile(words)          // or a .spv file's Data
py.source                                             // PyShader
py.warnings                                           // constructs with no exact PyShader spelling
```

Interface variables are named through the `FragmentInterface` (default
`.nucleant`, like the compiler): `gl_FragCoord` is `frag_coord`, the push
constant at offset 0 is `time`, and so on; anything the interface does not
describe keeps its SPIR-V name, with a warning, or takes the `--rename` one.
GLSL `out` parameters become tuple returns, uniforms read inside helpers are
threaded in as parameters, `for (int i = 0; i < n; ++i)` comes back as
`for i in range(n)`, `a && b` as `a and b` — the shape the hand ports in
[Examples/shadertoy/pyshader/](Examples/shadertoy/pyshader/) have. The tests
send every ShaderToy example through glslang, the decompiler and the compiler.

Only fragment stages are handled. Module-level (`Private`) variables come
back as module variables with `global`. Textures are reported rather than
translated, since the fragment target has none. An instruction with no
PyShader spelling is refused with an error that names its opcode.

## Documentation

The docs site (MkDocs + Material) lives in [docs/](docs/) and runs every
example live in the browser: the compiler built to WebAssembly compiles the
page's Python to SPIR-V, naga turns it into WGSL, WebGPU draws it. The
[mkdocs-pyshader](mkdocs-pyshader/) plugin provides the `pyshader`,
`pyshader-preview` and `pyshader-edit` (Monaco) fences.

```sh
uv sync --group docs            # mkdocs-material + the plugin
python3 scripts/build_wasm.py   # PyShaderWasm/ (wasm Swift SDK) and NagaWasm/ (Rust) -> plugin assets
node scripts/check_docs.mjs     # every snippet in docs/ through both wasm modules
uv run mkdocs serve
```

## Development

```sh
swift test                          # every example through spirv-val; ShaderToy GLSL through glslang and back
uv run scripts/build_wasm.py --only swift   # src/pyshader_builder/pyshader.wasm, for the build backend
uv run --group test pytest python-tests     # the build backend
./scripts/validate_examples.sh
```

Targets: `PyShader` is the compiler; `Spirv2PyShader` the decompiler;
`pyshaderc` and `spirv2py` their command lines. The SPIR-V opcode and enum
tables (generated from the Khronos grammar, so every instruction and operand
value has a name), the instruction encoding and a word-stream reader, shared
by both directions, live in
[SpirvCore](https://github.com/NucleantUI/SpirvCore), a package of its own.

Compiler sources: `Frontend/` validates the module and collects definitions,
`Codegen/` lowers statements and expressions (`ShaderCompiler+GLES2` the OpenGL ES 2 entry points), `GLES2/` runs that SPIR-V
through `Spirv2GLSL` (`Sources/Spirv2GLSL`), `Builtins/` is the function
table, `SPIRV/` assembles the module. Locals are `OpVariable`s with load/store at
every use (no SSA construction); control flow is `OpSelectionMerge` /
`OpLoopMerge`; literal conversions fold into constants; 16-bit types add the
`Float16` / `Int16` capabilities on demand. Offline optimisation:
`spirv-opt --target-env=vulkan1.0 -O`.

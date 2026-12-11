//
//  PyShaderConfig.swift
//  PyShaderConfig
//
//  `pyshader.toml`: which PyShader files a package compiles to SPIR-V, and
//  how. Read by `pyshaderc --config` and by the package plugins, which find
//  it at the root of the package.
//
//      site-packages = ".venv/lib/python3.13/site-packages"   # optional, for every section
//
//      [globals]                            # optional: what every section starts from
//      target = "compute"
//
//      [clouds]
//      source = "Shaders/clouds.py"
//      output = "Resources/clouds.spv"      # optional: <section>.spv
//      target = "compute"                   # optional: fragment | compute | graphics
//      content = true                       # optional: the content image, y-up
//      content-top-down = true              # optional: the content image, top-down
//      textures-top-down = true             # optional: the `Texture` parameters, top-down
//      arguments = ["gain:float", "tint:float4"]
//      optimize = ["-O"]                    # optional: spirv-opt passes
//      format = "gles2"                     # optional: spirv | gles2 (OpenGL ES 2)
//
//  With `format = "gles2"`, `output` is where the `.vert` and `.frag` files
//  go (its extension replaced), or with `single-file = true` the one file
//  holding both; `uv-top-down` (a boolean), `position-attribute`, `texcoord-attribute`,
//  `color-attribute`, `color-uniform`, `opacity-uniform`,
//  `position-matrices` (an array), `uv-varying`, `color-varying`,
//  `content-sampler`, `position-size` (2, 3 or 4) and `attributes` (an array
//  of `"name:kind"`, `--attribute`) are pyshaderc's flags of the same names.
//
//  `[globals]` takes any section key but `source` and `output`. A section's
//  own key replaces the global one, an array included. A global that does
//  not apply to a section's format (a gles2 key for spirv, `optimize` for
//  gles2) is left out of that section.
//
//  Paths are relative to the folder the file is in. Only the TOML this needs
//  is read: tables, and keys holding strings, booleans or arrays of strings.
//
//  Foundation only: this file is also compiled into the plugins, which can
//  depend on nothing else.
//

import Foundation

struct PyShaderConfig: Equatable {
    /// One `[name]` table: a source file and the SPIR-V file it becomes.
    struct Section: Equatable {
        let name: String
        let source: String
        let output: String
        let target: String
        let content: Bool
        let arguments: [String]
        /// spirv-opt flags (`-O`, `-Os`, `--strip-debug`, …), run in order; none by default.
        let optimize: [String]
        /// The content image stored top-down, as NucleantUI hands a module
        /// every image; implies `content`.
        var contentIsTopDown = false
        /// `spirv`, or `gles2`: GLSL ES 1.00 for OpenGL ES 2.
        var format = "spirv"
        /// The textures, every `Texture` parameter of the entry points, stored
        /// top-down; y-up by default.
        var texturesAreTopDown = false
        /// gles2: both stages in one file rather than a `.vert` and a `.frag`.
        var singleFile = false
        /// gles2: the names and vertex-stage options given, as pyshaderc's flags.
        var gles2Arguments: [String] = []

        /// The files the section writes: `output`, or for gles2 without
        /// `singleFile` the `.vert` and `.frag` beside it, its extension replaced.
        var outputs: [String] {
            guard format == "gles2", !singleFile else { return [output] }
            let stem = (output as NSString).deletingPathExtension
            return [stem + ".vert", stem + ".frag"]
        }
    }

    /// The gles2 keys holding one name, each pyshaderc's flag of the same name.
    static let gles2NameKeys = [
        "position-attribute", "texcoord-attribute", "color-attribute", "color-uniform",
        "opacity-uniform", "uv-varying", "color-varying", "content-sampler",
    ]
    /// Every gles2-only key.
    static let gles2Keys = gles2NameKeys + ["position-matrices", "single-file", "uv-top-down", "position-size", "attributes"]

    /// Every key a section sets.
    static let sectionKeys = ["source", "output", "target", "content", "content-top-down", "textures-top-down", "arguments", "optimize", "format"] + gles2Keys
    /// The table every section starts from; not a shader.
    static let globalsName = "globals"
    /// The keys only a shader's own section sets.
    static let shaderKeys = ["source", "output"]

    /// The file's name, at the root of the package.
    static let fileName = "pyshader.toml"
    static let targets = ["fragment", "compute", "graphics"]
    static let formats = ["spirv", "gles2"]

    /// The general `site-packages`, when given.
    let sitePackages: String?
    let sections: [Section]

    struct ParseError: Error, CustomStringConvertible {
        let message: String
        let line: Int
        var description: String { "\(PyShaderConfig.fileName), line \(line): \(message)" }
    }

    init(sitePackages: String?, sections: [Section]) {
        self.sitePackages = sitePackages
        self.sections = sections
    }

    init(contentsOf url: URL) throws {
        try self.init(parsing: String(contentsOf: url, encoding: .utf8))
    }

    init(parsing text: String) throws {
        enum Value { case string(String), bool(Bool), strings([String]), int(Int) }
        var top: [String: (Value, Int)] = [:]
        var tables: [(name: String, line: Int, keys: [String: (Value, Int)])] = []

        let lines = text.split(separator: "\n", omittingEmptySubsequences: false).map(String.init)
        var i = 0
        while i < lines.count {
            let number = i + 1
            var line = Self.stripComment(lines[i]).trimmingCharacters(in: .whitespaces)
            i += 1
            if line.isEmpty { continue }
            if line.hasPrefix("[") {
                guard line.hasSuffix("]"), !line.hasPrefix("[[") else {
                    throw ParseError(message: "a table header is `[name]`", line: number)
                }
                let name = line.dropFirst().dropLast().trimmingCharacters(in: .whitespaces)
                let unquoted = name.count >= 2 && name.first == "\"" && name.last == "\"" ? String(name.dropFirst().dropLast()) : name
                guard !unquoted.isEmpty, !unquoted.contains(".") || name.first == "\"" else {
                    throw ParseError(message: "`[\(name)]`: a section is one name, not a dotted path", line: number)
                }
                if tables.contains(where: { $0.name == unquoted }) {
                    throw ParseError(message: "section `\(unquoted)` is defined twice", line: number)
                }
                tables.append((unquoted, number, [:]))
                continue
            }
            guard let eq = line.firstIndex(of: "=") else {
                throw ParseError(message: "expected `key = value`", line: number)
            }
            let key = line[..<eq].trimmingCharacters(in: .whitespaces)
            var raw = line[line.index(after: eq)...].trimmingCharacters(in: .whitespaces)
            // An array may continue over several lines until its `]`.
            if raw.hasPrefix("[") {
                while !Self.closesArray(raw), i < lines.count {
                    raw += " " + Self.stripComment(lines[i]).trimmingCharacters(in: .whitespaces)
                    i += 1
                }
            }
            line = raw
            let value: Value
            if line == "true" {
                value = .bool(true)
            } else if line == "false" {
                value = .bool(false)
            } else if let n = Int(line) {
                value = .int(n)
            } else if line.hasPrefix("[") {
                guard line.hasSuffix("]") else { throw ParseError(message: "`\(key)`: unterminated array", line: number) }
                var items: [String] = []
                var rest = Substring(line.dropFirst().dropLast())
                while true {
                    rest = rest.drop(while: { $0 == " " || $0 == "\t" })
                    if rest.isEmpty { break }
                    guard let (string, after) = Self.string(rest) else {
                        throw ParseError(message: "`\(key)`: an array holds strings", line: number)
                    }
                    items.append(string)
                    rest = after.drop(while: { $0 == " " || $0 == "\t" })
                    if rest.first == "," { rest = rest.dropFirst() } else if !rest.isEmpty {
                        throw ParseError(message: "`\(key)`: expected `,` between items", line: number)
                    }
                }
                value = .strings(items)
            } else if let (string, after) = Self.string(Substring(line)), after.allSatisfy(\.isWhitespace) {
                value = .string(string)
            } else {
                throw ParseError(message: "`\(key)`: expected a string, `true` / `false`, a whole number or an array of strings", line: number)
            }
            if tables.isEmpty {
                guard top[key] == nil else { throw ParseError(message: "`\(key)` is set twice", line: number) }
                top[key] = (value, number)
            } else {
                guard tables[tables.count - 1].keys[key] == nil else { throw ParseError(message: "`\(key)` is set twice", line: number) }
                tables[tables.count - 1].keys[key] = (value, number)
            }
        }

        func string(_ keys: [String: (Value, Int)], _ key: String, in owner: String) throws -> String? {
            guard let (value, line) = keys[key] else { return nil }
            guard case .string(let s) = value else { throw ParseError(message: "\(owner)`\(key)` must be a string", line: line) }
            return s
        }

        for (key, (_, line)) in top where key != "site-packages" {
            throw ParseError(message: "unknown key `\(key)`; outside a section only `site-packages` is set", line: line)
        }
        let sitePackages = try string(top, "site-packages", in: "")

        let globals = tables.first(where: { $0.name == Self.globalsName })?.keys ?? [:]
        for (key, (_, line)) in globals {
            if Self.shaderKeys.contains(key) {
                throw ParseError(message: "[\(Self.globalsName)] `\(key)` is set in each shader's own section", line: line)
            }
            if !Self.sectionKeys.contains(key) {
                throw ParseError(message: "[\(Self.globalsName)] unknown key `\(key)`", line: line)
            }
        }

        var sections: [Section] = []
        for table in tables where table.name != Self.globalsName {
            for (key, (_, line)) in table.keys where !Self.sectionKeys.contains(key) {
                throw ParseError(message: "[\(table.name)] unknown key `\(key)`", line: line)
            }
            // The section's own keys over the global ones.
            var keys = table.keys.merging(globals) { own, _ in own }
            /// The table a key's value comes from, for messages: the section, or `globals`.
            func owner(_ key: String? = nil) -> String {
                if let key, table.keys[key] == nil { return "[\(Self.globalsName)] " }
                return "[\(table.name)] "
            }
            func bool(_ key: String) throws -> Bool {
                guard let (value, line) = keys[key] else { return false }
                guard case .bool(let b) = value else { throw ParseError(message: "\(owner(key))`\(key)` must be `true` or `false`", line: line) }
                return b
            }
            guard let source = try string(keys, "source", in: owner()) else {
                throw ParseError(message: "\(owner())needs `source = \"path/to/shader.py\"`", line: table.line)
            }
            let target = try string(keys, "target", in: owner("target")) ?? "fragment"
            guard Self.targets.contains(target) else {
                throw ParseError(message: "\(owner("target"))`target` is one of \(Self.targets.joined(separator: ", ")), not `\(target)`", line: keys["target"]!.1)
            }
            let format = try string(keys, "format", in: owner("format")) ?? "spirv"
            guard Self.formats.contains(format) else {
                throw ParseError(message: "\(owner("format"))`format` is one of \(Self.formats.joined(separator: ", ")), not `\(format)`", line: keys["format"]!.1)
            }
            // A global that does not apply to this section's format is not this section's.
            for key in format == "gles2" ? ["optimize"] : Self.gles2Keys where table.keys[key] == nil {
                keys[key] = nil
            }
            let content = try bool("content")
            let contentIsTopDown = try bool("content-top-down")
            let texturesAreTopDown = try bool("textures-top-down")
            var arguments: [String] = []
            if let (value, line) = keys["arguments"] {
                guard case .strings(let a) = value else { throw ParseError(message: "\(owner("arguments"))`arguments` must be an array of `\"name:kind\"`", line: line) }
                for argument in a where argument.split(separator: ":").count != 2 {
                    throw ParseError(message: "\(owner("arguments"))argument `\(argument)` must be `\"name:kind\"`", line: line)
                }
                arguments = a
            }
            var optimize: [String] = []
            if let (value, line) = keys["optimize"] {
                guard case .strings(let flags) = value else { throw ParseError(message: "\(owner("optimize"))`optimize` must be an array of spirv-opt flags, like `[\"-O\"]`", line: line) }
                for flag in flags where !flag.hasPrefix("-") {
                    throw ParseError(message: "\(owner("optimize"))optimizer flag `\(flag)` must start with `-`, as spirv-opt spells it", line: line)
                }
                optimize = flags
            }
            if format == "gles2", !optimize.isEmpty {
                throw ParseError(message: "\(owner("optimize"))`optimize` runs spirv-opt, which does not apply to `format = \"gles2\"`", line: keys["optimize"]!.1)
            }
            if format != "gles2", let key = Self.gles2Keys.first(where: { keys[$0] != nil }) {
                throw ParseError(message: "\(owner(key))`\(key)` applies to `format = \"gles2\"`", line: keys[key]!.1)
            }
            let singleFile = try bool("single-file")
            var gles2Arguments: [String] = []
            if try bool("uv-top-down") { gles2Arguments.append("--uv-top-down") }
            for key in Self.gles2NameKeys {
                if let name = try string(keys, key, in: owner(key)) { gles2Arguments += ["--" + key, name] }
            }
            if let (value, line) = keys["position-matrices"] {
                guard case .strings(let matrices) = value else { throw ParseError(message: "\(owner("position-matrices"))`position-matrices` must be an array of uniform names", line: line) }
                for matrix in matrices { gles2Arguments += ["--position-matrix", matrix] }
            }
            if let (value, line) = keys["position-size"] {
                guard case .int(let n) = value, (2...4).contains(n) else { throw ParseError(message: "\(owner("position-size"))`position-size` is 2, 3 or 4", line: line) }
                gles2Arguments += ["--position-size", String(n)]
            }
            if let (value, line) = keys["attributes"] {
                guard case .strings(let attributes) = value else { throw ParseError(message: "\(owner("attributes"))`attributes` must be an array of `\"name:kind\"`", line: line) }
                for attribute in attributes {
                    let parts = attribute.split(separator: ":")
                    guard parts.count == 2, ["float", "float2", "float3", "float4"].contains(String(parts[1])) else {
                        throw ParseError(message: "\(owner("attributes"))attribute `\(attribute)` must be `\"name:kind\"`, kind one of float, float2, float3, float4", line: line)
                    }
                    gles2Arguments += ["--attribute", attribute]
                }
            }
            let defaultOutput = format == "spirv" ? "\(table.name).spv" : singleFile ? "\(table.name).glsl" : table.name
            let output = try string(keys, "output", in: owner()) ?? defaultOutput
            sections.append(Section(name: table.name, source: source, output: output, target: target, content: content || contentIsTopDown, arguments: arguments, optimize: optimize, contentIsTopDown: contentIsTopDown, format: format, texturesAreTopDown: texturesAreTopDown, singleFile: singleFile, gles2Arguments: gles2Arguments))
        }
        guard !sections.isEmpty else {
            throw ParseError(message: "no sections: add a `[name]` table with a `source` for each shader", line: 1)
        }
        let outputs = sections.flatMap(\.outputs)
        if let duplicate = outputs.first(where: { o in outputs.filter { $0 == o }.count > 1 }) {
            throw ParseError(message: "two sections write `\(duplicate)`", line: 1)
        }
        self.init(sitePackages: sitePackages, sections: sections)
    }

    /// `pyshaderc`'s arguments for a section, `root` being the config file's folder.
    func compilerArguments(for section: Section, root: URL, output: URL) -> [String] {
        var args = [root.appendingPathComponent(section.source).path, "-o", output.path, "--target", section.target]
        if section.contentIsTopDown { args.append("--content-top-down") } else if section.content { args.append("--content") }
        if section.texturesAreTopDown { args.append("--textures-top-down") }
        for argument in section.arguments { args += ["--arg", argument] }
        for flag in section.optimize { args += ["--optimize", flag] }
        if section.format != "spirv" { args += ["--format", section.format] }
        if section.singleFile { args.append("--single-file") }
        args += section.gles2Arguments
        if let sitePackages { args += ["--site-packages", root.appendingPathComponent(sitePackages).path] }
        return args
    }

    // MARK: - Inputs

    /// Every file a section's build reads, for a build system to rerun it when
    /// one changes: the config, each `.py` file beside the source and below
    /// its folder (local modules), and the `.py` files of the PyShader
    /// packages in the site-packages folder it uses — the given one, or the
    /// nearest `.venv`'s above the source.
    func inputFiles(for section: Section, root: URL, configFile: URL) -> [URL] {
        let source = root.appendingPathComponent(section.source).standardizedFileURL
        var files = [configFile, source]
        files += Self.pythonFiles(under: source.deletingLastPathComponent())
        let sites: [URL]
        if let sitePackages {
            sites = [root.appendingPathComponent(sitePackages).standardizedFileURL]
        } else if let venv = Self.nearestVenv(from: source.deletingLastPathComponent()) {
            sites = Self.sitePackages(in: venv)
        } else {
            sites = []
        }
        for site in sites { files += Self.moduleFiles(inSitePackages: site) }
        var seen: Set<String> = []
        return files.filter { seen.insert($0.path).inserted }
    }

    /// The `.py` files of the packages a site-packages folder declares under
    /// the `pyshader.modules` entry point, editable installs (`.pth`) included.
    static func moduleFiles(inSitePackages site: URL) -> [URL] {
        let fm = FileManager.default
        let entries = ((try? fm.contentsOfDirectory(atPath: site.path)) ?? []).sorted()
        var declared: [String] = []
        var folders = [site]
        for entry in entries {
            let url = site.appendingPathComponent(entry)
            if entry.hasSuffix(".dist-info"), let text = try? String(contentsOf: url.appendingPathComponent("entry_points.txt"), encoding: .utf8) {
                declared += declaredModules(entryPoints: text)
            } else if entry.hasSuffix(".pth"), let text = try? String(contentsOf: url, encoding: .utf8) {
                for line in text.split(whereSeparator: \.isNewline) {
                    let path = line.trimmingCharacters(in: .whitespaces)
                    if path.isEmpty || path.hasPrefix("#") || path.hasPrefix("import ") || path.hasPrefix("import\t") { continue }
                    folders.append(path.hasPrefix("/") ? URL(fileURLWithPath: path) : site.appendingPathComponent(path))
                }
            }
        }
        var files: [URL] = []
        for folder in folders {
            for module in declared {
                let parts = module.split(separator: ".").map(String.init)
                // The packages above it (`shaderlib/__init__.py` for `shaderlib.noise`);
                // `pyshader` itself is the compiler's builtin, never read.
                for depth in parts.indices.dropLast() where parts[...depth] != ["pyshader"] {
                    let initFile = folder.appendingPathComponent(parts[...depth].joined(separator: "/") + "/__init__.py")
                    if fm.fileExists(atPath: initFile.path) { files.append(initFile) }
                }
                let path = parts.joined(separator: "/")
                let file = folder.appendingPathComponent(path + ".py")
                if fm.fileExists(atPath: file.path) { files.append(file) }
                files += pythonFiles(under: folder.appendingPathComponent(path))
            }
        }
        return files
    }

    /// The modules an `entry_points.txt`'s `[pyshader.modules]` section names,
    /// dotted (`noise`, `pyshader.stdlib`).
    static func declaredModules(entryPoints text: String) -> [String] {
        var modules: [String] = []
        var inSection = false
        for raw in text.split(whereSeparator: \.isNewline) {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if line.hasPrefix("[") { inSection = line == "[pyshader.modules]"; continue }
            guard inSection, let eq = line.firstIndex(of: "=") else { continue }
            let value = line[line.index(after: eq)...].trimmingCharacters(in: .whitespaces)
            if let module = value.split(separator: ":").first.map(String.init), !module.isEmpty, !modules.contains(module) {
                modules.append(module)
            }
        }
        return modules
    }

    static func pythonFiles(under folder: URL) -> [URL] {
        guard let walker = FileManager.default.enumerator(at: folder, includingPropertiesForKeys: nil, options: [.skipsHiddenFiles]) else { return [] }
        var files: [URL] = []
        for case let url as URL in walker where url.pathExtension == "py" {
            files.append(url.standardizedFileURL)
        }
        return files.sorted { $0.path < $1.path }
    }

    static func nearestVenv(from folder: URL) -> URL? {
        var dir = folder.standardizedFileURL
        while true {
            let venv = dir.appendingPathComponent(".venv")
            var isDir: ObjCBool = false
            if FileManager.default.fileExists(atPath: venv.path, isDirectory: &isDir), isDir.boolValue { return venv }
            // Stop at the root by its path: the parent of a folder URL
            // `file:///` is `file:///../`, so comparing parent and child
            // never ends.
            if dir.path == "/" { return nil }
            dir = dir.deletingLastPathComponent()
        }
    }

    static func sitePackages(in venv: URL) -> [URL] {
        let lib = venv.appendingPathComponent("lib")
        let versions = (try? FileManager.default.contentsOfDirectory(atPath: lib.path))?.filter { $0.hasPrefix("python") }.sorted() ?? []
        return versions.map { lib.appendingPathComponent($0).appendingPathComponent("site-packages") }
            .filter { FileManager.default.fileExists(atPath: $0.path) }
    }

    // MARK: - Lexing

    /// The line without a trailing `# comment` (a `#` inside a string stays).
    private static func stripComment(_ line: String) -> String {
        var quote: Character?
        var escaped = false
        for (offset, c) in line.enumerated() {
            if let q = quote {
                if escaped { escaped = false } else if c == "\\" && q == "\"" { escaped = true } else if c == q { quote = nil }
            } else if c == "\"" || c == "'" {
                quote = c
            } else if c == "#" {
                return String(line.prefix(offset))
            }
        }
        return line
    }

    private static func closesArray(_ text: String) -> Bool {
        text.hasSuffix("]")
    }

    /// A basic (`"..."`, with escapes) or literal (`'...'`) string at the start of `text`, and what follows it.
    private static func string(_ text: Substring) -> (String, Substring)? {
        guard let quote = text.first, quote == "\"" || quote == "'" else { return nil }
        var out = ""
        var i = text.index(after: text.startIndex)
        while i < text.endIndex {
            let c = text[i]
            if c == quote { return (out, text[text.index(after: i)...]) }
            if c == "\\" && quote == "\"" {
                i = text.index(after: i)
                guard i < text.endIndex else { return nil }
                switch text[i] {
                case "n": out.append("\n")
                case "t": out.append("\t")
                case "\\": out.append("\\")
                case "\"": out.append("\"")
                default: return nil
                }
            } else {
                out.append(c)
            }
            i = text.index(after: i)
        }
        return nil
    }
}

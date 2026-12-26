"""Check actual local artifacts without executing their contents."""
import ast
import json
from pathlib import Path
import sys
import tomllib
import xml.etree.ElementTree as ET


def _unique(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Duplicate JSON key")
        result[name] = value
    return result


def _invalid_constant(_):
    raise ValueError("Non-finite JSON number")


def _recursive_wrapper(tree):
    # Only flag a single unconditional forwarding return. Conditional
    # recursion, decorators, local variables and imported aliases are valid.
    bindings = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            body = node.body[1:] if ast.get_docstring(node) is not None else node.body
            call = body[0].value if len(body) == 1 and isinstance(body[0], ast.Return) else None
            args = node.args
            params = [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
            bindings[node.name] = None
            if (not node.decorator_list and isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                    and not any(a and a.arg == call.func.id for a in params)):
                bindings[node.name] = call
        elif isinstance(node, ast.Assign):
            target = bindings.get(node.value.id) if isinstance(node.value, ast.Name) else None
            for name in node.targets:
                if isinstance(name, ast.Name):
                    bindings[name.id] = target
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for item in node.names:
                bindings.pop(item.asname or item.name.split(".")[0], None)
        elif isinstance(node, (ast.ClassDef, ast.AsyncFunctionDef)):
            bindings.pop(node.name, None)
    for name, call in bindings.items():
        if call and bindings.get(call.func.id) is call:
            return (f"Recursive wrapper at line {call.lineno}: {name} calls back into itself via "
                    f"{call.func.id}. Check rebinding. Re-export the import directly or use a distinct alias.")


def verify(source: Path) -> str:
    kind = source.suffix.lower()
    if kind not in (".py", ".json", ".xml", ".toml"):
        raise ValueError("Unknown file type")
    with source.open("rb") as stream:
        data = stream.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        return "Syntax unchecked: larger than 1 MiB."
    try:
        text = data.decode("utf-8-sig")
        if kind == ".json":
            json.loads(text, object_pairs_hook=_unique, parse_constant=_invalid_constant)
        elif kind == ".toml":
            tomllib.loads(text)
        elif kind == ".xml":
            if "<!DOCTYPE" in text or "<!ENTITY" in text or "\0" in text:
                return "Syntax unchecked: unsupported XML."
            ET.fromstring(text)
        elif kind == ".py":
            # No imports, evaluation, bytecode cache or project commands.
            tree = ast.parse(text, filename=source.name)
            compile(tree, source.name, "exec", dont_inherit=True)
            warning = _recursive_wrapper(tree)
            if warning:
                return warning
    except UnicodeDecodeError:
        return "Syntax unchecked: expected UTF-8."
    except (SyntaxError, ValueError, ET.ParseError, RecursionError, OverflowError) as error:
        message = getattr(error, "msg", None) or str(error)
        line = getattr(error, "lineno", None)
        location = f" line {line}" if line else ""
        return f"Syntax FAIL ({kind}{location}): {message[:250]}. Fix the saved file with edit."
    return f"Syntax PASS ({kind}). Content and behavior still require verification."


def main(argv):
    source = Path(argv[0])
    if source.suffix.lower() in (".csv", ".tsv"):
        from piharness.table_evidence import profile
        return profile(source, *(Path(name) for name in argv[1:3]))
    return verify(source)


if __name__ == "__main__":
    try:
        print(json.dumps(main(sys.argv[1:])))
    except (OSError, ValueError) as error:
        print(json.dumps(f"File check unavailable: {str(error)[:200]}"))

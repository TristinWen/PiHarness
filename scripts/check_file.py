"""Check actual local artifacts without executing their contents."""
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
            compile(text, source.name, "exec", dont_inherit=True)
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
        return profile(source, Path(argv[1]) if len(argv) == 2 else None)
    return verify(source)


if __name__ == "__main__":
    try:
        print(json.dumps(main(sys.argv[1:])))
    except (OSError, ValueError) as error:
        print(json.dumps(f"File check unavailable: {str(error)[:200]}"))

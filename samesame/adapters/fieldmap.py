"""Config-driven adapter: a new supplier is a JSON file, not new code.

Config:
    {"explode": "options" | null,             array that holds one element per option
     "fields": {canonical_field: spec}}

A spec is a path string, or an object:
    {"path": "a.b", "as": "float", "split": [",", 0], "equals": "Y", "map": {..}, "default": x}
A path starting with '@' is read from the exploded option element instead of the product.
"""


def _get(obj, path):
    for part in path.split("."):
        if obj is None:
            return None
        if isinstance(obj, list):
            obj = obj[int(part)] if part.isdigit() and int(part) < len(obj) else None
        else:
            obj = obj.get(part)
    return obj


def _value(spec, product, option):
    if isinstance(spec, str):
        spec = {"path": spec}
    if "const" in spec:
        return spec["const"]
    path = spec["path"]
    val = _get(option, path[1:]) if path.startswith("@") else _get(product, path)
    if val is None or val == "":
        return spec.get("default")
    if "split" in spec:
        sep, idx = spec["split"]
        parts = str(val).split(sep)
        val = parts[idx].strip() if idx < len(parts) else None
        if val in (None, ""):
            return spec.get("default")
    if "equals" in spec:
        return str(val).strip().lower() == str(spec["equals"]).lower()
    if "map" in spec:
        val = spec["map"].get(str(val), val)
    kind = spec.get("as")
    if kind == "float":
        return float(val)
    if kind == "int":
        return int(float(val))
    if kind == "bool":
        return bool(val) if not isinstance(val, str) else val.strip().lower() in ("y", "yes", "true", "1")
    return val


def parse(record, config, supplier, vertical):
    options = _get(record, config["explode"]) if config.get("explode") else [None]
    for option in options or []:
        row = {"supplier": supplier, "vertical": vertical, "attrs": {}}
        for field, spec in config["fields"].items():
            val = _value(spec, record, option)
            if field.startswith("attrs."):
                if val is not None:
                    row["attrs"][field[6:]] = val
            else:
                row[field] = val
        row.setdefault("option", "")
        row["option"] = row["option"] or ""
        notes = row.pop("option_notes", None)              # free text that belongs to this option
        if notes:
            row["description"] = " ".join(x for x in (row.get("description"), notes) if x)
        if row.get("available") is None:
            row["available"] = True
        yield row

"""Conservative three-way merging of parts, properties, and geometry groups."""
from dataclasses import dataclass, asdict
import hashlib

from .sexpr import parse, properties, replace_spans


@dataclass
class Conflict:
    id: str
    path: str
    part: str
    field: str
    base: str
    local: str
    remote: str
    local_author: str = ""
    remote_author: str = ""
    kind: str = "property"

    def to_dict(self):
        return asdict(self)


def choose(base, local, remote):
    if local == remote or remote == base:
        return local, False
    if local == base:
        return remote, False
    return local, True


def identity(node):
    props = properties(node)
    return props["ApiumPartId"].value(2) if "ApiumPartId" in props else "name:" + node.value()


def symbols(text):
    return {identity(n): n for n in parse(text).children if n.kind == "symbol"}


def structure(text, node):
    # Keep geometry, flags, unknown nodes, and property presentation together.
    changes = []
    for prop in properties(node).values():
        changes.append((prop.start, prop.end, ""))
    stripped = replace_spans(text[node.start:node.end], [(a-node.start, b-node.start, c) for a,b,c in changes])
    import re
    return " ".join(re.findall(r'"(?:\\.|[^"\\])*"|[()]|[^\s()"]+',stripped))


def merge_symbols(base, local, remote, path, authors=("", ""), decisions=None):
    decisions = decisions or {}
    sets = [symbols(text) for text in (base, local, remote)]
    # Match a legacy identity migration and concurrent additions by name. Names
    # are a fallback only when no established base UUID connects the versions.
    aliases = {}
    replacements = set()
    for group in sets:
        for identifier,node in group.items():
            aliases.setdefault(node.value(),[]).append(identifier)
    for name,identifiers in aliases.items():
        canonical = next((key for key in identifiers if key in sets[0]),identifiers[0])
        base_node = sets[0].get(canonical)
        if base_node is not None and not canonical.startswith("name:") and any(key != canonical for key in identifiers):
            replacements.add(canonical)
        if base_node is None or canonical.startswith("name:") or canonical in replacements:
            for group in sets:
                for key,node in list(group.items()):
                    if node.value() == name and key != canonical:
                        group[canonical] = group.pop(key)
    output, conflicts = [], []
    for identifier in dict.fromkeys([*sets[2], *sets[1], *sets[0]]):
        nodes = [group.get(identifier) for group in sets]
        texts = [text[n.start:n.end] if n else None for text,n in zip((base,local,remote),nodes)]
        selected, conflict = choose(*texts)
        part = next(n.value() for n in nodes if n)
        def resolve(field, values, kind="property"):
            key = hashlib.sha256((path + "\0" + identifier + "\0" + field + "\0" + repr(values)).encode()).hexdigest()
            if key in decisions:
                return values[1 if decisions[key] == "local" else 2]
            conflicts.append(Conflict(key, path, part, field, *(v or "" for v in values), *authors, kind))
            return values[1]
        if not conflict:
            if selected is not None:
                output.append(selected)
            continue
        if identifier in replacements:
            selected = resolve("Part replaced",texts,"part")
            if selected is not None:
                output.append(selected)
            continue
        if any(n is None for n in nodes):
            if nodes[0] is None and nodes[1] is not None and nodes[2] is not None:
                def without_id(text):
                    node = parse(text)
                    identifier = properties(node).get("ApiumPartId")
                    return replace_spans(text,[(identifier.start,identifier.end,"")]) if identifier else text
                if without_id(texts[1]) == without_id(texts[2]):
                    output.append(texts[2])
                    continue
            selected = resolve("Part added or removed", texts, "part")
            if selected is not None:
                output.append(selected)
            continue
        props = [properties(n) for n in nodes]
        # Rebuild from the chosen complete geometry version, then merge values.
        structures = [structure(text,n) for text,n in zip((base,local,remote),nodes)]
        geometry, collision = choose(*structures)
        if collision:
            geometry = resolve("Symbol geometry and presentation", texts, "geometry")
            selected = geometry
        else:
            index = structures.index(geometry)
            selected = texts[index]
        selected_node = parse(selected)
        selected_props = properties(selected_node)
        changes, additions = [], []
        for field in sorted(set().union(*(p.keys() for p in props))):
            if field in ("Search", "ki_keywords"):
                continue
            values = [p[field].value(2) if field in p else None for p in props]
            value, collision = choose(*values)
            if collision:
                value = resolve(field, values)
            existing = selected_props.get(field)
            if value is None:
                if existing:
                    changes.append((existing.start, existing.end, ""))
            else:
                from .sexpr import quoted
                templates = []
                for document,prop_set in zip((base,local,remote),props):
                    prop = prop_set.get(field)
                    if prop:
                        template = document[prop.start:prop.end]
                        template = replace_spans(template,[(prop.atoms[2][1]-prop.start,prop.atoms[2][2]-prop.start,'""')])
                        templates.append(template)
                    else:
                        templates.append(None)
                template,collision = choose(*templates)
                if collision:
                    template = resolve("Presentation: " + field,templates,"geometry")
                if template is None:
                    template = next(t for t in templates if t is not None)
                atom = parse(template).atoms[2]
                replacement = replace_spans(template,[(atom[1],atom[2],quoted(value))])
                if existing:
                    changes.append((existing.start,existing.end,replacement))
                else:
                    additions.append(replacement)
        if additions:
            changes.append((selected_node.end-1, selected_node.end-1, "\n    " + "\n    ".join(additions)))
        selected = replace_spans(selected, changes)
        from .library_ops import generate_search_value
        from .sexpr import set_properties
        final_props = properties(parse(selected))
        if any('Search' in group for group in props):
            manual = [group['Search'].value(2) if 'Search' in group and
                      group['Search'].value(2) != generate_search_value(group['Value'].value(2) if 'Value' in group else '')
                      else None for group in props]
            search, collision = choose(*manual)
            if collision:
                search = resolve('Search', manual)
            search = search if search is not None else generate_search_value(final_props['Value'].value(2) if 'Value' in final_props else '')
            wrapper = "(kicad_symbol_lib " + selected + ")"
            wrapper = set_properties(wrapper, parse(selected).value(), {"Search": search})
            node = next(n for n in parse(wrapper).children if n.kind == "symbol")
            selected = wrapper[node.start:node.end]
        # Keywords derived from independent property edits must not conflict.
        # Merge only the free terms using ordinary three-way membership rules.
        from .search import custom_terms, keywords
        prop_values = [{key: prop.value(2) for key, prop in group.items()} for group in props]
        free_sets = [set(custom_terms(group)) for group in prop_values]
        extras = []
        for term in sorted(set.union(*free_sets)):
            keep, _ = choose(*(term in group for group in free_sets))
            if keep:
                extras.append(term)
        wrapper = '(kicad_symbol_lib ' + selected + ')'
        final = {key: prop.value(2) for key, prop in properties(parse(selected)).items()}
        wrapper = set_properties(wrapper, parse(selected).value(), {'ki_keywords': keywords(final, extras=extras)})
        node = next(n for n in parse(wrapper).children if n.kind == 'symbol')
        selected = wrapper[node.start:node.end]
        output.append(selected)
    # Unknown library-level fields participate in the three-way comparison too.
    headers = []
    for document in (base,local,remote):
        root = parse(document)
        headers.append(replace_spans(document,[(n.start,n.end,"") for n in root.children if n.kind == "symbol"]))
    import re
    normalized = [" ".join(re.findall(r'"(?:\\.|[^"\\])*"|[()]|[^\s()"]+',header)) for header in headers]
    selected_header,collision = choose(*normalized)
    header = headers[normalized.index(selected_header)]
    if collision:
        key = hashlib.sha256((path+"\0header"+repr(headers)).encode()).hexdigest()
        if key in decisions:
            header = headers[1 if decisions[key] == "local" else 2]
        else:
            conflicts.append(Conflict(key,path,path,"Library format and header",*headers,*authors,"file"))
    selected_document = (base,local,remote)[headers.index(header)]
    root = parse(selected_document)
    children = [n for n in root.children if n.kind == "symbol"]
    changes = [(n.start,n.end,"") for n in children]
    changes.append((root.end-1,root.end-1,"\n  " + "\n  ".join(output) + "\n"))
    return replace_spans(selected_document,changes), conflicts


def merge_file(base, local, remote, path, authors=("", ""), decisions=None):
    selected, conflict = choose(base, local, remote)
    if not conflict:
        return selected, []
    if path.endswith(".kicad_sym") and all(v is not None for v in (base,local,remote)):
        try:
            text, conflicts = merge_symbols(*(v.decode("utf-8") for v in (base,local,remote)), path, authors, decisions)
            return text.encode("utf-8"), conflicts
        except (ValueError, UnicodeError, IndexError):
            pass
    key = hashlib.sha256((path + repr((base,local,remote))).encode()).hexdigest()
    if decisions and key in decisions:
        return (local if decisions[key] == "local" else remote), []
    def description(value):
        if value is None:
            return "Removed"
        if path.endswith((".kicad_mod", ".kicad_sym")):
            return value.decode("utf-8", errors="replace")
        return "Changed file: " + str(len(value)) + " bytes"
    kind = "geometry" if path.endswith(".kicad_mod") else "file"
    return local, [Conflict(key,path,path,"File changed",*(description(v) for v in (base,local,remote)),*authors,kind)]


def coupled_geometry_conflicts(trees, symbol_path, authors, decisions=None):
    """A pin change and another client's pad/model change require one decision.

    Return forced asset variants and symbol geometry overrides; property values
    still flow through the ordinary independent-property merge.
    """
    decisions = decisions or {}
    documents = [tree.get(symbol_path,b"").decode("utf-8") for tree in trees]
    if not all(documents):
        return {}, {}, []
    groups = [symbols(doc) for doc in documents]
    forced, geometry, conflicts = {}, {}, []
    for identifier in set(groups[0]) & set(groups[1]) & set(groups[2]):
        nodes = [group[identifier] for group in groups]
        props = [properties(node) for node in nodes]
        references = [p["Footprint"].value(2) if "Footprint" in p else "" for p in props]
        footprints = set()
        for reference in references:
            name = reference.split(":")[-1]
            for tree in trees:
                footprints.update(path for path in tree if path.endswith("/"+name+".kicad_mod"))
        models = set()
        for tree in trees:
            for path in footprints:
                if path not in tree:
                    continue
                for node in parse(tree[path].decode("utf-8")).children:
                    if node.kind == "model":
                        basename = node.value().replace("\\","/").split("/")[-1]
                        models.update(p for p in tree if p.endswith("/"+basename))
        group_paths = footprints | models
        signatures = []
        for tree,doc,node,reference in zip(trees,documents,nodes,references):
            signatures.append((structure(doc,node),reference,tuple((p,tree.get(p)) for p in sorted(group_paths))))
        if signatures[1] == signatures[0] or signatures[2] == signatures[0] or signatures[1] == signatures[2]:
            continue
        values = [doc[node.start:node.end] for doc,node in zip(documents,nodes)]
        key = hashlib.sha256((symbol_path + identifier + repr(signatures)).encode()).hexdigest()
        if key not in decisions:
            conflicts.append(Conflict(key,symbol_path,nodes[0].value(),"Pin, pad and model geometry",*values,*authors,"geometry"))
        else:
            index = 1 if decisions[key] == "local" else 2
            forced.update({path:trees[index].get(path) for path in group_paths})
            geometry[identifier] = (values[index],references[index])
    return forced,geometry,conflicts


def apply_geometry_overrides(text, overrides):
    """Keep independently merged property values on the chosen geometry."""
    changes = []
    for identifier,node in symbols(text).items():
        if identifier not in overrides:
            continue
        body,reference = overrides[identifier]
        from .sexpr import set_properties
        values = {key:prop.value(2) for key,prop in properties(node).items()}
        values["Footprint"] = reference
        wrapped = set_properties("(kicad_symbol_lib " + body + ")",parse(body).value(),values)
        selected = next(n for n in parse(wrapped).children if n.kind == "symbol")
        changes.append((node.start,node.end,wrapped[selected.start:selected.end]))
    return replace_spans(text,changes)


def coupled_logo_conflicts(trees, authors=("", ""), decisions=None):
    """Merge disjoint variants; decide source/deletion and variant collisions together."""
    import json
    decisions = decisions or {}
    groups = {}
    for tree in trees:
        for path, data in tree.items():
            if path.startswith("assets/logos/") and path.endswith("/logo.json"):
                try:
                    record = json.loads(data)
                    groups.setdefault(record["slug"].casefold(), {"prefixes": set(), "name": record["name"]})["prefixes"].add(path.rsplit("/", 1)[0] + "/")
                except (ValueError, KeyError, TypeError):
                    continue  # Native validation rejects damaged metadata before installation.
    forced, blocked, conflicts = {}, set(), []
    for slug, group in groups.items():
        paths = {p for tree in trees for p in tree if any(p.startswith(prefix) for prefix in group["prefixes"])}
        for tree in trees:
            for path in list(paths):
                if path not in tree or "/variants/" not in path or not path.endswith(".json"):
                    continue
                try:
                    filename = json.loads(tree[path])["filename"]
                    paths.update(p for t in trees for p in t if p.endswith("/" + filename))
                except (ValueError, TypeError, KeyError):
                    continue
        states = [{p: tree[p] for p in sorted(paths) if p in tree} for tree in trees]
        base, local, remote = states
        if local == base or remote == base or local == remote:
            continue
        cores = [{p: v for p, v in state.items() if p.startswith("assets/logos/") and "/variants/" not in p} for state in states]
        overlap = any(local.get(p) != base.get(p) and remote.get(p) != base.get(p) and local.get(p) != remote.get(p) for p in paths)
        if cores[1] == cores[2] and not overlap:
            continue
        key = hashlib.sha256(("logo:" + slug + repr(states)).encode()).hexdigest()
        blocked.update(paths)
        if key in decisions:
            selected = local if decisions[key] == "local" else remote
            forced.update({path: selected.get(path) for path in paths})
        else:
            descriptions = []
            for state in states:
                filenames = sorted(p.rsplit("/", 1)[-1] for p in state if p.endswith(".kicad_mod"))
                descriptions.append("\n".join(filenames) if state else "Removed")
            conflicts.append(Conflict(key, next(iter(sorted(group["prefixes"]))) + "logo.json", group["name"],
                                      "Logo family changes", *descriptions, *authors, "file"))
    return forced, blocked, conflicts

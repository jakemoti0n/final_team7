#!/usr/bin/env python3
"""Pi 저전력 패치 v3 (Python 3.9+, bash, 표준 라이브러리만 필요).

Python은 AST를 수정한 뒤 ast.unparse로 재생성하므로 주석/서식은 보존하지 않는다.
원본 3개는 실행별 power3-backup-<UTC>-<random>/ 아래에 보관한다.
대상 코드는 실행/import하지 않으며 모든 오류의 CLI 종료코드는 2이다.
"""

import argparse
import ast
import contextlib
from datetime import datetime, timezone
import io
import os
from pathlib import Path
import stat
import shlex
import subprocess
import sys
import tempfile
from unittest.mock import patch


def require(condition, message):
    if not condition:
        raise ValueError(message)


def assignment(node):
    if isinstance(node, ast.Assign) and len(node.targets) == 1:
        return node.targets[0], node.value
    if isinstance(node, ast.AnnAssign) and node.value is not None:
        return node.target, node.value
    return None, None


def literal(node, allowed, label):
    require(isinstance(node, ast.Constant) and type(node.value) in (int, float, str)
            and node.value in allowed, f'{label}: expected {allowed}, got {ast.dump(node)}')
    return node.value


def imports(tree, module):
    modules, symbols = set(), {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.asname or alias.name for alias in node.names if alias.name == module)
        elif isinstance(node, ast.ImportFrom) and node.module == module and node.level == 0:
            symbols.update({alias.asname or alias.name: alias.name for alias in node.names})
    return modules, symbols


def module_call(node, modules, symbols, name):
    return (isinstance(node, ast.Call) and
            ((isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)
              and node.func.value.id in modules and node.func.attr == name)
             or (isinstance(node.func, ast.Name) and symbols.get(node.func.id) == name)))


def python_patch(data, kind):
    tree = ast.parse(data)
    changed = 0
    if kind == 'camera':
        frames = [(node, value) for node in ast.walk(tree)
                  for target, value in [assignment(node)]
                  if isinstance(target, ast.Name) and target.id == 'FRAMES']
        require(len(frames) == 1, 'FRAMES: expected exactly one assignment')
        require(sum(isinstance(n, ast.Name) and n.id == 'FRAMES'
                    and isinstance(n.ctx, (ast.Store, ast.Del)) for n in ast.walk(tree)) == 1,
                'FRAMES: additional writes or deletion')
        value = frames[0][1]
        require(isinstance(value, ast.Constant) and type(value.value) is int,
                'FRAMES: expected an integer literal')
        require(literal(value, (5,), 'FRAMES') == 5,
                'FRAMES: must stay 5 (low-light regression)')

        modules, symbols = imports(tree, 'onnxruntime')
        constructors = [node for node in ast.walk(tree)
                        if module_call(node, modules, symbols, 'SessionOptions')]
        require(len(constructors) == 1, 'ONNX: expected exactly one imported SessionOptions call')
        constructor = constructors[0]
        require(not constructor.args, 'SessionOptions positional arguments unsupported')
        desired = {'intra_op_num_threads': 2, 'inter_op_num_threads': 1}
        keywords = {kw.arg: kw.value for kw in constructor.keywords}
        require(len(keywords) == len(constructor.keywords) and set(keywords) <= set(desired),
                'SessionOptions: unknown or duplicate constructor keywords')
        for key, value in keywords.items():
            require(isinstance(value, ast.Constant) and type(value.value) is int and value.value >= 0,
                    f'SessionOptions {key}: expected a nonnegative integer')
        owners = [node for node in ast.walk(tree) if assignment(node)[1] is constructor]
        require(len(owners) == 1 and isinstance(assignment(owners[0])[0], ast.Name),
                'SessionOptions must be assigned to a single name')
        owner = owners[0]
        option_name = assignment(owner)[0].id
        stores = [node for node in ast.walk(tree) if isinstance(node, ast.Name)
                  and node.id == option_name and isinstance(node.ctx, ast.Store)]
        require(len(stores) == 1, 'SessionOptions name is reassigned or scope-ambiguous')
        suites = [value for node in ast.walk(tree) for _, value in ast.iter_fields(node)
                  if isinstance(value, list) and owner in value]
        require(len(suites) == 1, 'SessionOptions statement suite is ambiguous')
        suite = suites[0]
        insertion = suite.index(owner) + 1
        additions = []
        for key, wanted in desired.items():
            writes = [node for node in ast.walk(tree) if isinstance(node, ast.Attribute)
                      and isinstance(node.value, ast.Name) and node.value.id == option_name
                      and node.attr == key and isinstance(node.ctx, (ast.Store, ast.Del))]
            require(len(writes) <= 1, f'SessionOptions {key}: multiple writes')
            if writes:
                statements = [node for node in suite if assignment(node)[0] is writes[0]]
                require(len(statements) == 1 and suite.index(statements[0]) >= insertion,
                        f'SessionOptions {key}: assignment must follow constructor in same suite')
                statement = statements[0]
                value = assignment(statement)[1]
                require(isinstance(value, ast.Constant) and type(value.value) is int and value.value >= 0,
                        f'SessionOptions {key}: expected a nonnegative integer')
                # No call may use the options before its property is configured.
                for earlier in suite[insertion:suite.index(statement)]:
                    earlier_target, earlier_value = assignment(earlier)
                    if (isinstance(earlier_target, ast.Attribute)
                            and isinstance(earlier_target.value, ast.Name)
                            and earlier_target.value.id == option_name
                            and earlier_target.attr in desired
                            and isinstance(earlier_value, ast.Constant)):
                        continue
                    require(not any(isinstance(n, ast.Name) and n.id == option_name
                                    and isinstance(n.ctx, ast.Load) for n in ast.walk(earlier)),
                            f'SessionOptions {key}: options used before configuration')
                if value.value != wanted:
                    value.value = wanted
                    changed += 1
            else:
                additions.append(ast.Assign(
                    targets=[ast.Attribute(value=ast.Name(id=option_name, ctx=ast.Load()),
                                           attr=key, ctx=ast.Store())], value=ast.Constant(wanted)))
                changed += 1
        if constructor.keywords:
            constructor.keywords = []
            changed += 1
        suite[insertion:insertion] = additions
    else:
        modules, symbols = imports(tree, 'time')
        sleeps = [node for node in ast.walk(tree)
                  if module_call(node, modules, symbols, 'sleep') and len(node.args) == 1
                  and not node.keywords and isinstance(node.args[0], ast.Constant)
                  and type(node.args[0].value) in (int, float) and node.args[0].value in (0.1, 0.2)]
        require(sleeps, 'connector: no imported sleep(0.1/0.2) call')
        for node in sleeps:
            if node.args[0].value != 0.2:
                node.args[0].value = 0.2
                changed += 1
        modules, symbols = imports(tree, 'os')
        defaults = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            if not isinstance(node.args[0], ast.Constant) or node.args[0].value != 'WCOOL':
                continue
            environ_get = (isinstance(node.func, ast.Attribute) and node.func.attr == 'get'
                           and isinstance(node.func.value, ast.Attribute)
                           and node.func.value.attr == 'environ'
                           and isinstance(node.func.value.value, ast.Name)
                           and node.func.value.value.id in modules)
            require(environ_get or module_call(node, modules, symbols, 'getenv'),
                    'WCOOL: unsupported environment lookup')
            require(len(node.args) == 2 and not node.keywords, 'WCOOL: expected explicit default')
            defaults.append(node.args[1])
        require(len(defaults) == 1, 'WCOOL: expected exactly one environment default')
        value = defaults[0]
        old = literal(value, ('45', '10', 45, 10, 45.0, 10.0), 'WCOOL default')
        new = '10' if isinstance(old, str) else type(old)(10)
        if old != new:
            value.value = new
            changed += 1
    if not changed:
        return data, 0
    ast.fix_missing_locations(tree)
    output = (ast.unparse(tree) + '\n').encode('utf-8')
    ast.parse(output)
    return output, changed


def bash_check(data):
    result = subprocess.run(['bash', '-n'], input=data, capture_output=True)
    require(result.returncode == 0, f'bash -n: {result.stderr.decode(errors="replace").strip()}')


def shell_tokens(text):
    """Yield shell word source spans; never search inside comments or quoted words.

    Deliberately fail closed for heredocs/substitutions: bash -n alone cannot
    determine which embedded text is a live assignment.
    """
    index = 0
    while index < len(text):
        char = text[index]
        if char in ' \t\r':
            index += 1
            continue
        if char == '#':
            while index < len(text) and text[index] != '\n':
                index += 1
            continue
        start = index
        if char in '\n;&|()<>':
            if text[index:index + 2] == '<<':
                raise ValueError('boot: heredocs unsupported')
            index += 1
            yield start, index, char
            continue
        quote = None
        while index < len(text):
            char = text[index]
            if char == '\\' and quote != "'":
                index += 2
                continue
            if char in "\"'":
                if quote == char:
                    quote = None
                elif quote is None:
                    quote = char
            if quote != "'" and (char == '`' or text[index:index + 2] == '$('):
                raise ValueError('boot: command substitutions unsupported')
            if quote is None and char in ' \t\r\n;&|()<>':
                break
            index += 1
        require(quote is None, 'boot: unterminated quote')
        yield start, index, text[start:index]


def shell_patch(data):
    bash_check(data)
    text = data.decode('utf-8')
    spans = []
    assignment_position = True
    found = 0
    for start, end, raw in shell_tokens(text):
        if raw in ('\n', ';', '&', '|', '(', ')'):
            assignment_position = True
            continue
        if raw == '\\\n':
            continue
        words = shlex.split(raw, comments=False, posix=True)
        require(len(words) == 1, 'boot: unsupported shell token')
        word = words[0]
        if assignment_position and word.startswith('WCOOL='):
            require(word in ('WCOOL=0', 'WCOOL=10'), 'boot: WCOOL must be 0 or 10')
            require(raw.startswith('WCOOL='), 'boot: quoted assignment name unsupported')
            found += 1
            if word != 'WCOOL=10':
                spans.append((start, end, 'WCOOL=10'))
        elif assignment_position and word in ('export', 'env', 'readonly', 'then', 'do', 'else'):
            continue
        elif assignment_position and '=' in word and word.split('=', 1)[0].isidentifier():
            continue
        else:
            assignment_position = False
    require(found > 0, 'boot: no live WCOOL assignment')
    # Reassemble lexer-recognized assignment nodes, never replace source strings.
    parts, cursor = [], 0
    for start, end, value in spans:
        parts.extend((text[cursor:start], value))
        cursor = end
    parts.append(text[cursor:])
    output = ''.join(parts).encode('utf-8')
    bash_check(output)
    return output, len(spans)


def prepare(data, kind):
    output, count = shell_patch(data) if kind == 'boot' else python_patch(data, kind)
    verify_final(output, kind)
    return output, count


def verify_final(data, kind):
    # Reparse the bytes and require that all targets already have their final values.
    verified, remaining = shell_patch(data) if kind == 'boot' else python_patch(data, kind)
    require(remaining == 0 and verified == data, f'{kind}: post-patch value validation failed')


def staged_file(path, data, metadata):
    descriptor, name = tempfile.mkstemp(prefix=f'.{path.name}.power3-', dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fchown(stream.fileno(), metadata.st_uid, metadata.st_gid)
            os.fchmod(stream.fileno(), stat.S_IMODE(metadata.st_mode))
            os.fsync(stream.fileno())
        return temporary
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def apply_patch_files(paths):
    """Preflight all three files before any write; replace, or restore all replaced files."""
    paths = [Path(os.path.abspath(path)) for path in paths]
    require(len(paths) == 3 and len(set(paths)) == 3, 'expected three distinct paths')
    require(len({path.name for path in paths}) == 3, 'backup filenames must be distinct')
    records, errors = [], []
    for path, kind in zip(paths, ('camera', 'connector', 'boot')):
        try:
            metadata = path.lstat()
            require(stat.S_ISREG(metadata.st_mode), f'{path}: expected regular non-symlink file')
            data = path.read_bytes()
            output, count = prepare(data, kind)
            records.append((path, kind, metadata, data, output, count))
        except Exception as exc:
            errors.append(f'{path}: {exc}')
    require(not errors, 'preflight failed:\n' + '\n'.join(errors))
    require(len({(r[2].st_dev, r[2].st_ino) for r in records}) == 3, 'targets share an inode')
    changed = [r for r in records if r[5]]
    if not changed:
        print('SKIP 3/3 (100%): all settings already applied')
        return 0
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ-')
    backup = Path(tempfile.mkdtemp(prefix='power3-backup-' + stamp, dir=paths[0].parent))
    print(f'BACKUP {backup}')
    staged, replaced = {}, []
    try:
        for path, kind, metadata, data, output, count in records:
            # Exclusive creation: even duplicate basenames cannot overwrite a backup.
            with (backup / path.name).open('xb') as stream:
                stream.write(data)
                stream.flush()
                os.fchmod(stream.fileno(), stat.S_IMODE(metadata.st_mode))
                os.fsync(stream.fileno())
        for path, kind, metadata, data, output, count in changed:
            temporary = staged_file(path, output, metadata)
            staged[path] = temporary
            actual = temporary.read_bytes()
            require(actual == output, f'{path}: staged content mismatch')
            verify_final(actual, kind)
        # Recheck snapshots only after ALL temporary files have passed validation.
        for path, kind, metadata, data, output, count in records:
            current = path.lstat()
            require((current.st_dev, current.st_ino, current.st_mtime_ns, current.st_mode) ==
                    (metadata.st_dev, metadata.st_ino, metadata.st_mtime_ns, metadata.st_mode)
                    and path.read_bytes() == data, f'{path}: changed during preflight')
        for index, (path, kind, metadata, data, output, count) in enumerate(changed, 1):
            os.replace(staged[path], path)
            replaced.append((path, metadata, data))
            require(path.read_bytes() == output, f'{path}: installed content mismatch')
            verify_final(path.read_bytes(), kind)
            print(f'APPLY {index}/{len(changed)} ({index * 100 // len(changed)}%): {path} ({count} items)')
    except BaseException as exc:
        failures = []
        for path, metadata, data in reversed(replaced):
            temporary = None
            try:
                temporary = staged_file(path, data, metadata)
                os.replace(temporary, path)
                os.utime(path, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))
                require(path.read_bytes() == data, f'{path}: restoration mismatch')
            except BaseException as rollback_error:
                failures.append(f'{path}: {rollback_error}')
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        if failures:
            raise RuntimeError(f'{exc}; ROLLBACK FAILED; backup={backup}: ' + '; '.join(failures)) from exc
        raise
    finally:
        for temporary in staged.values():
            temporary.unlink(missing_ok=True)
    print(f'DONE completed={len(changed)} skipped={3 - len(changed)} failed=0')
    return len(changed)


def fixture(root, variant):
    camera, connector, boot = [root / name for name in
                               ('camera_server.py', 'tmp_w_connect_DELETE_ME.py', 'boot_all.sh')]
    done = variant == 'applied'
    mixed = variant == 'partial'
    if done:
        options = ('opts = ort.SessionOptions()\nopts.intra_op_num_threads = 2\n'
                   'opts.inter_op_num_threads = 1\n')
    elif mixed:
        options = 'opts = ort.SessionOptions()\nopts.intra_op_num_threads = 2\n'
    else:
        options = 'opts = ort.SessionOptions(intra_op_num_threads=4, inter_op_num_threads=4)\n'
    camera.write_text('import onnxruntime as ort\n'
                      '# FRAMES = 5 is only a comment\n'
                      'decoy = "FRAMES = 5; ort.SessionOptions()"\n'
                      f'FRAMES = 5\n' + options +
                      'session = ort.InferenceSession("model.onnx", sess_options=opts)\n')
    connector.write_text('import os\nimport time\n'
                         'decoy = "time.sleep(0.1); WCOOL=45"\n'
                         f'COOL = float(os.environ.get("WCOOL", "{10 if done else 45}"))\n'
                         f'time.sleep({0.2 if done or mixed else 0.1})\n')
    boot.write_text('#!/bin/bash\n# WCOOL=0\necho "WCOOL=0"\n'
                    f'export WTH=150 WWIN=86400 WCOOL={10 if done else 0}\n')
    boot.chmod(0o755)
    return [camera, connector, boot]


def self_test():
    with tempfile.TemporaryDirectory(prefix='power3-v3-selftest-', dir='/tmp') as directory:
        root = Path(directory)
        for index, variant in enumerate(('original', 'applied', 'partial'), 1):
            case = root / variant
            case.mkdir()
            paths = fixture(case, variant)
            with contextlib.redirect_stdout(io.StringIO()):
                apply_patch_files(paths)
            first = [p.read_bytes() for p in paths]
            metadata = [p.stat().st_mtime_ns for p in paths]
            with contextlib.redirect_stdout(io.StringIO()):
                changed = apply_patch_files(paths)
            require(changed == 0, 'second run changed files')
            require(first == [p.read_bytes() for p in paths], 'not byte-idempotent')
            require(metadata == [p.stat().st_mtime_ns for p in paths], 'skip rewrote a file')
            tree = ast.parse(paths[0].read_bytes())
            frames = [n.value.value for n in ast.walk(tree) if isinstance(n, ast.Assign)
                      and any(isinstance(t, ast.Name) and t.id == 'FRAMES' for t in n.targets)]
            require(frames == [5], 'FRAMES mismatch')
            attrs = {n.targets[0].attr: ast.literal_eval(n.value) for n in ast.walk(tree)
                     if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Attribute)}
            require(attrs == {'intra_op_num_threads': 2, 'inter_op_num_threads': 1}, 'ONNX mismatch')
            require(any(isinstance(n, ast.Constant) and n.value == 'FRAMES = 5; ort.SessionOptions()'
                        for n in ast.walk(tree)), 'camera string decoy changed')
            require(all(not n.keywords for n in ast.walk(tree) if isinstance(n, ast.Call)
                        and isinstance(n.func, ast.Attribute) and n.func.attr == 'SessionOptions'),
                    'SessionOptions still has constructor keywords')
            connector_tree = ast.parse(paths[1].read_bytes())
            calls = [n for n in ast.walk(connector_tree) if isinstance(n, ast.Call)]
            require(any(isinstance(n.func, ast.Attribute) and n.func.attr == 'sleep'
                        and ast.literal_eval(n.args[0]) == 0.2 for n in calls), 'sleep mismatch')
            require(any(len(n.args) == 2 and isinstance(n.args[0], ast.Constant)
                        and n.args[0].value == 'WCOOL' and ast.literal_eval(n.args[1]) == '10'
                        for n in calls), 'WCOOL default mismatch')
            require(any(isinstance(n, ast.Constant) and n.value == 'time.sleep(0.1); WCOOL=45'
                        for n in ast.walk(connector_tree)), 'connector string decoy changed')
            require('# WCOOL=0\necho "WCOOL=0"' in paths[2].read_text(),
                    'shell comment/string decoy changed')
            result = subprocess.run(['bash', '-c', 'source "$1" >/dev/null; test "$WCOOL" = 10',
                                     'self-test', str(paths[2])], check=False)
            require(result.returncode == 0, 'boot WCOOL mismatch')
            require(stat.S_IMODE(paths[2].stat().st_mode) == 0o755, 'mode lost')
            print(f'PASS {index}/3 ({index * 100 // 3}%) {variant}: apply -> rerun(skip) -> values')

        case = root / 'preflight'
        case.mkdir()
        paths = fixture(case, 'original')
        for bad_index, bad_data in ((0, b'FRAMES = 99\n'), (1, b'import time\ntime.sleep(9)\n'),
                                    (2, b'if then\n')):
            original = paths[bad_index].read_bytes()
            paths[bad_index].write_bytes(bad_data)
            before = [p.read_bytes() for p in paths]
            before_entries = set(case.iterdir())
            result = subprocess.run([sys.executable, '-O', str(Path(__file__).resolve()),
                                     '--camera', str(paths[0]), '--connector', str(paths[1]),
                                     '--boot', str(paths[2])], capture_output=True, text=True)
            require(result.returncode == 2, f'preflight exit != 2: {result.stderr}')
            require(before == [p.read_bytes() for p in paths], 'preflight wrote target')
            require(before_entries == set(case.iterdir()), 'preflight created backup/temp')
            paths[bad_index].write_bytes(original)
        print('PASS preflight: all 3 invalid targets -> exit 2, zero writes (python -O)')

        before = [p.read_bytes() for p in paths]
        real_replace = os.replace
        for failure_at in (2, 3):
            count = 0

            def fail_replace(source, destination):
                nonlocal count
                count += 1
                if count == failure_at:
                    raise OSError('injected replace failure')
                return real_replace(source, destination)

            failed = False
            with patch.object(os, 'replace', fail_replace), contextlib.redirect_stdout(io.StringIO()):
                try:
                    apply_patch_files(paths)
                except OSError:
                    failed = True
            require(failed, 'replace failure did not propagate')
            require(before == [p.read_bytes() for p in paths], 'rollback mismatch')
        backups = list(case.glob('power3-backup-*'))
        require(len(backups) == 2, 'backup directories not unique')
        require(all((backup / paths[0].name).read_bytes() == before[0] for backup in backups),
                'backup overwritten or incomplete')
        print('PASS rollback: failures at replace 2/3 restore every replaced file; unique backups')

        real_stage = staged_file

        def corrupt_stage(path, data, metadata):
            temporary = real_stage(path, data, metadata)
            temporary.write_bytes(b'invalid syntax (\n')
            return temporary

        failed = False
        with patch.dict(globals(), {'staged_file': corrupt_stage}), \
                patch.object(os, 'replace') as replacement, contextlib.redirect_stdout(io.StringIO()):
            try:
                apply_patch_files(paths)
            except ValueError:
                failed = True
            require(replacement.call_count == 0, 'replaced before all staged files validated')
        require(failed and before == [p.read_bytes() for p in paths], 'staging validation failed')
        print('PASS staging: corrupt temporary file rejected before any replacement')
    print('SELF-TEST PASS')
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    base = Path('/home/automaton/pipe/7_trigger')
    parser.add_argument('--camera', type=Path, default=base / 'camera_server.py')
    parser.add_argument('--connector', type=Path, default=base / 'tmp_w_connect_DELETE_ME.py')
    parser.add_argument('--boot', type=Path, default=base / 'boot_all.sh')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    try:
        if args.self_test:
            return self_test()
        apply_patch_files([args.camera, args.connector, args.boot])
        return 0
    except Exception as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())

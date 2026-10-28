"""Preview or apply KiCad search keywords to a registered library or folder."""
import argparse
from pathlib import Path
import sys
import time
from apium_lib import config
from apium_lib.library_transactions import LibraryTransaction
from apium_lib.search import refresh_keywords


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--library', required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    settings = config.SettingsStore().load()
    library = next((lib for lib in settings.libraries if args.library in (lib.name, str(lib.root))), None)
    if library is None:
        library = config.LibraryPaths.discover(Path(args.library))
    started = time.perf_counter()
    original = library.symbols.read_bytes().decode('utf-8')
    updated, preview = refresh_keywords(original)
    print(f'{library.name}: {len(preview)} symbols to update')
    for name, old, new in preview[:5]:
        print(f'  {name}\n    before: {old}\n    after:  {new}')
    if args.apply and preview:
        with LibraryTransaction(library, 'chore: update component search keywords',
                                include_models=False, normalize_ids=False) as transaction:
            path = transaction.staged.symbols
            if path.read_bytes().decode('utf-8') != original:
                raise RuntimeError('Library changed since preview; retry the command')
            path.write_bytes(updated.encode('utf-8'))
        print('Applied as one local transaction.')
    elif not args.apply:
        print('Preview only; use --apply to save.')
    print(f'Elapsed: {time.perf_counter()-started:.3f}s')


if __name__ == '__main__':
    main()

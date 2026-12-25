#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Measure existing plugin catalog responses on an owned synthetic shape server.

Only --mutate-synthetic performs writes, through the kit's existing admin API.
Reports contain field names, counts and comparisons, never response values.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import time


def measure(device):
    result = {}
    for name, path in {
        'books': '/books?page=1&size=100&sort=recently_updated&order=desc',
        'epub': '/books?page=1&size=100&format=epub&sort=recently_updated&order=desc',
        'manifest': '/manifest?size=200',
        'libraries': '/sections/libraries?size=100',
        'collections': '/sections/collections?size=100',
        'scopes': '/sections/smart-scopes?size=100',
        'booksSize200': '/books?size=200',
        'booksSize500': '/books?size=500',
        'booksFields': '/books?size=1&fields=id',
    }.items():
        start = time.monotonic()
        try:
            response = device.call('GET', '/plugin/catalog' + path)
        except Exception as error:
            result[name] = {'errorType': type(error).__name__, 'http': getattr(error, 'status', None)}
            continue
        rows = response.get('items', response.get('entries', []))
        result[name] = {
            'secondsHost': round(time.monotonic() - start, 3),
            'fields': sorted(response), 'rowFields': sorted(rows[0]) if rows else [],
            'rows': len(rows), 'total': response.get('total'),
            'size': response.get('size'), 'hasNext': response.get('hasNext'),
        }
        if name == 'manifest' and rows:
            result[name]['fileFields'] = sorted(rows[0]['files'][0])
    return result


def mutations(kit, admin, device, output):
    rows = device.call('GET', '/plugin/catalog/books?size=100&format=epub&sort=title')['items']
    target = rows[0]['id']

    def snapshot():
        listing = device.call('GET', '/plugin/catalog/books?size=100&sort=recently_updated&order=desc')
        detail = device.call('GET', f'/plugin/catalog/books/{target}')
        manifest = device.call('GET', f'/plugin/catalog/manifest?ids={target}')
        return listing, detail, manifest.get('items')

    def change(name, action):
        before, detail_before, manifest_before = snapshot()
        try:
            action()
        except Exception as error:
            output[name] = {'errorType': type(error).__name__, 'http': getattr(error, 'status', None)}
            return
        after, detail_after, manifest_after = snapshot()
        # Detail and listing use the same book clock; progress has a separate clock.
        output[name] = {
            'bookTimestampChanged': detail_before.get('updatedAt') != detail_after.get('updatedAt'),
            'detailChanged': detail_before != detail_after,
            'globalTotalChanged': before.get('total') != after.get('total'),
            'globalHeadIdsChanged': [r['id'] for r in before['items']] != [r['id'] for r in after['items']],
            'manifestRowChanged': manifest_before != manifest_after,
        }
        if name in ('tags', 'genres'):
            time.sleep(2)
            _, _, idle_manifest = snapshot()
            output[name]['manifestRowChangedAfterIdle'] = manifest_before != idle_manifest

    def metadata(payload):
        admin.call('PATCH', f'/books/{target}/metadata', payload)

    change('title', lambda: metadata({'title': 'Delta synthetic title'}))
    change('description', lambda: metadata({'description': 'Delta synthetic description'}))
    change('authors', lambda: metadata({'authors': ['Delta synthetic author']}))
    change('tags', lambda: metadata({'tags': ['Delta synthetic tag']}))
    change('genres', lambda: metadata({'genres': ['Delta synthetic genre']}))
    change('seriesMemberships', lambda: metadata({'seriesMemberships': [
        {'seriesName': 'Delta synthetic primary', 'seriesIndex': '1'},
        {'seriesName': 'Delta synthetic secondary', 'seriesIndex': '2'},
    ]}))

    def cover(shade):
        boundary = 'delta-synthetic-cover'
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="cover.png"\r\n'
                'Content-Type: image/png\r\n\r\n').encode() + kit._png(120, 180, shade) + f'\r\n--{boundary}--\r\n'.encode()
        admin.call('POST', f'/books/{target}/cover', data=body, ok=(200, 201, 204),
                   headers={'Content-Type': 'multipart/form-data; boundary=' + boundary})

    change('coverAdd', lambda: cover(45))
    change('coverReplace', lambda: cover(165))
    for status in ['reading', 'read', 'unread', 'want_to_read']:
        change('status_' + status, lambda s=status: device.call(
            'PUT', f'/plugin/catalog/books/{target}/read-status', {'status': s}))

    suffix = str(time.time_ns())
    collection = admin.call('POST', '/collections', {'name': 'Delta synthetic collection ' + suffix, 'icon': 'Book'})['id']
    change('collectionAdd', lambda: admin.call('POST', f'/collections/{collection}/books', {'bookIds': [target]}))
    change('collectionRemove', lambda: admin.call('DELETE', f'/collections/{collection}/books', {'bookIds': [target]}, ok=(200, 204)))

    # Replace a member behind the unchanged first page. Totals/head equality must
    # not authorize skipping the list. Read the scoped list through the plugin.
    members = [r['id'] for r in rows]
    members += [r['id'] for r in device.call('GET', '/plugin/catalog/books?size=100&page=2&format=epub&sort=title')['items']]
    members = [i for i in members if i != target][:110]
    admin.call('POST', f'/collections/{collection}/books', {'bookIds': members})
    path = f'/plugin/catalog/books?collectionId={collection}&size=100&sort=title'
    head_before = device.call('GET', path)
    tail = device.call('GET', path + '&page=2')['items'][-1]['id']
    # Use a title after the saved head; rename was measured separately above.
    metadata({'title': 'ZZZZ delta synthetic tail'})
    def swap():
        admin.call('DELETE', f'/collections/{collection}/books', {'bookIds': [tail]}, ok=(200, 204))
        admin.call('POST', f'/collections/{collection}/books', {'bookIds': [target]})
    change('collectionEqualCountSwap', swap)
    head_after = device.call('GET', path)
    output['collectionEqualCountSwap'].update(
        scopedTotalChanged=head_before['total'] != head_after['total'],
        scopedHeadIdsChanged=[r['id'] for r in head_before['items']] != [r['id'] for r in head_after['items']],
    )

    def scope_filter(value):
        return {'type': 'group', 'join': 'AND', 'rules': [
            {'type': 'rule', 'field': 'title', 'operator': 'contains', 'value': value}]}
    scope = admin.call('POST', '/smart-scopes', {'name': 'Delta synthetic scope ' + suffix, 'icon': 'Book',
                      'filter': scope_filter('B')})['id']
    change('scopeDefinition', lambda: admin.call('PATCH', f'/smart-scopes/{scope}',
                                                {'filter': scope_filter('ZZZZ')}))

    # The kit's generated upload is a new book; observations still use only GETs
    # through the plugin, exactly as the firmware does.
    library = int(admin.call('GET', '/libraries')[0]['id'])
    spec = json.loads(kit.SPEC.read_text())
    book = {'title': 'ZZZZ Delta synthetic addition ' + suffix, 'author': 'Delta synthetic author',
            'series': None, 'index': None, 'number': 99999, 'cover': False,
            'uuid': 'urn:uuid:00000000-0000-4000-8000-000000099999'}
    path = kit.STATE / 'delta-addition.epub'
    path.write_bytes(kit.epub_bytes(book, spec))
    before = device.call('GET', '/plugin/catalog/books?size=100&sort=recently_updated&order=desc')
    admin.upload(library, path)
    after = device.call('GET', '/plugin/catalog/books?size=100&sort=recently_updated&order=desc')
    added = next((r for r in after['items'] if r['title'] == book['title']), None)
    output['addition'] = {'globalTotalChanged': before['total'] != after['total'],
                          'newBookInHead': added is not None,
                          'newBookHasTimestamp': bool(added and added.get('updatedAt'))}

    victim = members[0]
    before = device.call('GET', '/plugin/catalog/books?size=100&sort=recently_updated&order=desc')
    admin.call('DELETE', '/books', {'bookIds': [victim]}, ok=(200, 204))
    after = device.call('GET', '/plugin/catalog/books?size=100&sort=recently_updated&order=desc')
    output['removal'] = {'globalTotalChanged': before['total'] != after['total'],
                         'globalHeadIdsChanged': [r['id'] for r in before['items']] != [r['id'] for r in after['items']]}
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--mutate-synthetic', action='store_true')
    args = parser.parse_args()
    state = args.state.resolve()
    # No arbitrary origin/account input; this tool cannot target a real server.
    project = (state / 'compose-project').read_text()
    assert project == 'booksync-refresh-shape-delta'
    # Ownership, not seed completion, permits API measurements. A failed seed
    # remains useful evidence but is never reported as a 10,020-book catalog.
    import subprocess
    owned = subprocess.check_output(['docker', 'ps', '--filter',
        'label=com.docker.compose.project=' + project, '--filter',
        'label=com.docker.compose.service=bookorbit', '--format', '{{.Names}}'], text=True)
    assert owned.strip() == project + '-bookorbit-1'
    ports = json.loads((state / 'ports.json').read_text())
    mapped = json.loads(subprocess.check_output(['docker', 'inspect', '--format',
        '{{json .NetworkSettings.Ports}}', project + '-bookorbit-1'], text=True))
    assert any(int(binding['HostPort']) == int(ports['app'])
               for binding in mapped.get('3000/tcp', []))
    os.environ['ORBIFY_E2E_STATE'] = str(state)
    import kit
    kit.SERVER = 'http://localhost:' + str(int(ports['app']))
    device = kit.Device(base=kit.SERVER)
    result = {'responses': measure(device)}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    try:
        if args.mutate_synthetic:
            admin = kit.Admin(base=kit.SERVER)
            admin.sign_in()
            result['changes'] = {}
            mutations(kit, admin, device, result['changes'])
            changes = result['changes']
            assert not any('errorType' in row for row in changes.values())
            for name in ('title', 'description', 'seriesMemberships', 'coverAdd', 'coverReplace'):
                assert changes[name]['bookTimestampChanged'], name
            for name in ('authors', 'tags', 'genres', 'status_reading', 'status_read',
                         'status_unread', 'status_want_to_read', 'collectionAdd', 'collectionRemove',
                         'collectionEqualCountSwap', 'scopeDefinition'):
                assert not changes[name]['bookTimestampChanged'], name
            for name in ('tags', 'genres'):
                assert changes[name]['detailChanged']
                assert not changes[name]['manifestRowChangedAfterIdle']
            assert not changes['collectionEqualCountSwap']['scopedTotalChanged']
            assert not changes['collectionEqualCountSwap']['scopedHeadIdsChanged']
            assert changes['addition']['globalTotalChanged'] and changes['addition']['newBookInHead']
            assert changes['removal']['globalTotalChanged']
            result['matrixAssertionsPassed'] = True
    finally:
        args.out.write_text(json.dumps(result, indent=2) + '\n')
    print('PASS aggregate-only delta API measurements recorded')


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        # Kit exceptions may contain reflected request/response values.
        print('Delta API probe failed:', type(error).__name__, 'status:', getattr(error, 'status', None))
        import traceback
        print('Probe frame lines:', [(f.name, f.lineno) for f in traceback.extract_tb(error.__traceback__)
                                     if Path(f.filename).name == Path(__file__).name])
        sys.exit(1)

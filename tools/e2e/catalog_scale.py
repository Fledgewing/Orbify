#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Large synthetic catalog for the pinned stage-0 server; no external library data.

The ordinary kit retains its real EPUBs for reader scenarios. These extra rows
exercise catalog enumeration only (their files are deliberately not downloaded).
Schema: BookOrbit c1dd6b4f, server/src/db/schema/{books,metadata,series,collections}.ts.
"""
import subprocess
import os
import json
import kit

BOOKS = 10020
AUTHORS = 1501
SERIES = 821
COLLECTIONS = 809


def seed():
    # Reserved fixture IDs keep the ordinary kit's role IDs stable and make this
    # idempotent. This executes only inside the kit's disposable Postgres service.
    sql = f"""
BEGIN;
INSERT INTO authors(id,name,sort_name)
SELECT 1000000+n, 'Synthetic Author '||lpad(n::text,4,'0'),
       'Sort '||lpad(({AUTHORS}-n)::text,4,'0') FROM generate_series(1,{AUTHORS}) n
ON CONFLICT DO NOTHING;
INSERT INTO book_series(id,name,normalized_name)
SELECT 1000000+n, 'Synthetic Series '||lpad(n::text,4,'0'),
       'synthetic series '||lpad(n::text,4,'0') FROM generate_series(1,{SERIES}) n
ON CONFLICT DO NOTHING;
INSERT INTO books(id,library_id,library_folder_id,folder_path,primary_author_sort_name,added_at,updated_at)
SELECT 1000000+n, f.library_id, f.id, '/data/synthetic-performance/'||n,
       'Sort '||lpad(({AUTHORS}-1-(n-1)%{AUTHORS})::text,4,'0'),
       '2024-01-01'::timestamptz + (n%29)*interval '1 day', '2024-01-01'::timestamptz
FROM generate_series(1,{BOOKS}) n CROSS JOIN (SELECT id,library_id FROM library_folders ORDER BY id LIMIT 1) f
ON CONFLICT DO NOTHING;
INSERT INTO book_files(id,book_id,library_folder_id,absolute_path,ino,size_bytes,file_hash,format,created_at,updated_at)
SELECT b.id,b.id,b.library_folder_id,b.folder_path||'/book.epub',b.id,4096,md5(b.id::text),'epub',
       '2024-01-01','2024-01-01' FROM books b WHERE b.id BETWEEN 1000001 AND {1000000+BOOKS}
ON CONFLICT DO NOTHING;
UPDATE books SET primary_file_id=id WHERE id BETWEEN 1000001 AND {1000000+BOOKS};
INSERT INTO book_metadata(book_id,title,series_id,series_name,series_index,published_year,published_date)
SELECT 1000000+n,'Synthetic Book '||lpad(n::text,5,'0'),1000001+(n-1)%{SERIES},
       'Synthetic Series '||lpad((1+(n-1)%{SERIES})::text,4,'0'), ((n-1)/{SERIES}+1)::text,
       CASE WHEN n%7<>0 THEN 1900+n%120 END,
       CASE WHEN n%11=0 THEN '2020-02-03'::date END
FROM generate_series(1,{BOOKS}) n ON CONFLICT DO NOTHING;
INSERT INTO book_authors(book_id,author_id,display_order)
SELECT 1000000+n,1000001+(n-1)%{AUTHORS},0 FROM generate_series(1,{BOOKS}) n ON CONFLICT DO NOTHING;
INSERT INTO book_series_memberships(book_id,series_id,series_index,display_order)
SELECT book_id,series_id,series_index,0 FROM book_metadata WHERE book_id BETWEEN 1000001 AND {1000000+BOOKS}
ON CONFLICT DO NOTHING;
INSERT INTO collections(id,user_id,name)
SELECT 1000000+n,(SELECT min(id) FROM users),'Synthetic Collection '||lpad(n::text,4,'0')
FROM generate_series(1,{COLLECTIONS}) n ON CONFLICT DO NOTHING;
INSERT INTO collection_books(collection_id,book_id)
SELECT 1000001+(n-1)%{COLLECTIONS},1000000+n FROM generate_series(1,{BOOKS}) n ON CONFLICT DO NOTHING;
COMMIT;
ANALYZE;
SELECT json_build_object('books',(SELECT count(*) FROM books WHERE status='present'),
    'authors',(SELECT count(*) FROM authors),'series',(SELECT count(*) FROM book_series),
    'collections',(SELECT count(*) FROM collections));
"""
    command = kit.compose_command('exec', '-T', 'postgres', 'sh', '-c',
                                  'psql -X -q -t -A -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"')
    result = subprocess.run(command, env={**os.environ, **kit.ENV}, input=sql, text=True, check=True, stdout=subprocess.PIPE)
    shape = json.loads(result.stdout.strip().splitlines()[-1])
    for key, minimum in dict(books=10000, authors=1500, series=800, collections=800).items():
        assert shape[key] >= minimum, f'insufficient synthetic {key}'
    (kit.STATE/'performance-shape.json').write_text(json.dumps(shape, indent=2)+'\n')
    print('Performance fixture: '+', '.join(f'{count} {kind}' for kind, count in shape.items()))
    return shape


if __name__ == '__main__':
    seed()

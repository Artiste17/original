# Evidence

Third-party records, held unmodified so that `tools/verify.py` runs offline. Each one can be fetched
again from its public source, and `python tools/fetch.py --recheck` does that and compares.

| file | what it is | where it comes from | sha256 |
|---|---|---|---|
| `sourceforge-fileapi-rss_2009-11-28.xml` | SourceForge's file-index feed for project 244765 (Bitcoin). For each file it served: byte size, MD5, release time. Written by SourceForge's file API. | Internet Archive capture of 28 Nov 2009 20:30:45 UTC: `https://web.archive.org/web/20091128203045id_/http://sourceforge.net/api/file/index/project-id/244765/rss` | `c30fa751f96e01ef1f866ce7145fb96bff3ae55ac79dbc4edff59e9d0c042404` |
| `swh-revision-ea330102.json` | The first revision of the project's SourceForge SVN repository: svn revision 1, no parent, 2009-08-30 03:46:39 UTC, account `sirius-m`, message "First commit". | Software Heritage API, fetched 13 Dec 2026: `https://archive.softwareheritage.org/api/1/revision/ea330102d2859aa81bdf27b089071782a2cdb210/` | `f378365f30394e04f72d79aa868a96511603848ae370a6be0afdcf1fedb79932` |
| `manifest-v0.1.3.tsv` | Every file in the selected archive: path, bytes, sha256, class, reason. | Written by `tools/verify.py --export` and compared with the archive on every run. | (regenerated, then compared) |

`verify.py` checks both files against their sha256 in `../PINS.json`, and checks the Software Heritage
record's fields (id, no parent, svn revision 1, repository uuid, date, author) against the values pinned
there. It does not recompute the Software Heritage identifier itself.

On 13 Dec 2026 `fetch.py --recheck` found the record re-fetched from the Internet Archive byte-identical to the
copy here, and every pinned field of the Software Heritage record unchanged.

"""Online lookups (A7, R16, R17.4): `http`, the one client every lookup goes through, with the gate
(R16.2), each host's pace (A7.2), the retries and R16.7's failures; `cache`, its answers kept in the
index's `lookup` table and the cache folder for 30 days (A7.7, R16.8); and a thin module per service
of R16.1 (`musicbrainz`, `coverart`, `lrclib`, `acoustid`), each turning a request into a URL and
an answer into plain data."""

# A8. Sync

How copies of one library on several computers find each other, trust each other and keep in step
(R20). Sync is the largest piece of MusiKata whose every part can go wrong in ways a person never
sees until a file is lost, so it is built as many small mechanisms, each a plain function or a small
class with no Qt, no socket and no clock of its own, tested alone on generated data, and a thin edge
that moves bytes between them (A8.20).

| Id | Item |
|---|---|
| A8.1 | [Core and edges](A8.01-core-and-edges.md) |
| A8.2 | [The modules](A8.02-modules.md) |
| A8.3 | [Libraries](A8.03-libraries.md) |
| A8.4 | [Each computer's key](A8.04-keys.md) |
| A8.5 | [Finding each other](A8.05-finding-each-other.md) |
| A8.6 | [The port and the connection](A8.06-port-and-connection.md) |
| A8.7 | [The firewall help](A8.07-firewall-help.md) |
| A8.8 | [Pairing](A8.08-pairing.md) |
| A8.9 | [The cluster](A8.09-cluster.md) |
| A8.10 | [The log](A8.10-log.md) |
| A8.11 | [Latest, and the merge](A8.11-merge.md) |
| A8.12 | [What a scan logs, the song record and the comparison](A8.12-scan-and-song-record.md) |
| A8.13 | [Applying a batch](A8.13-applying-a-batch.md) |
| A8.14 | [Moving files](A8.14-moving-files.md) |
| A8.15 | [Names across filesystems](A8.15-names-across-filesystems.md) |
| A8.16 | [Room](A8.16-room.md) |
| A8.17 | [Set aside](A8.17-set-aside.md) |
| A8.18 | [A shared folder's claim](A8.18-shared-folder-claim.md) |
| A8.19 | [The app's side](A8.19-app-side.md) |
| A8.20 | [How it is tested](A8.20-testing.md) |

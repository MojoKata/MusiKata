"""Sync (R20, A8): copies of one library on several computers finding each other, trusting each
other and keeping in step. Each module is one mechanism (A8.2): the logic takes plain data and a
clock and gives plain data back, with no socket, file or Qt inside; `store`, `net` and `engine` are
the edges that move bytes between them (A8.1). `keys` holds each computer's key pair and its
certificate (A8.4); `store` keeps it on disk, `net` owns the sockets, TLS and mDNS, and `engine`
runs them on the sync thread for the app."""

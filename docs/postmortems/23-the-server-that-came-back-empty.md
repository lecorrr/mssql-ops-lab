# 23 The server that came back empty

Every drill had been tried many times. Then the commands of the first page were given once more, one after the other, on
a computer that had never had the lab. The first drill took the power from the primary, another server took over after
26 seconds as always, and the old primary came back. But it was empty: no SQL Server, no cluster, only the name and the
address.

## What happened

| Time | |
|---|---|
| 02:14:27 | `make up` wants to make four servers, and there is no image for them yet. Compose builds it, once for each of the four. All of the results get the same name, and in the end it belongs to the last one |
| 02:14:53 | The four servers are made, from another of these results |
| 02:24:42 | The lab is up, and `make verify` finds nothing wrong |
| 02:26:22 | The drill takes the power from `sql1` |
| 02:27:34 | `sql1` gets its power back with `docker compose up`. Compose compares it with the image of that name, finds that they differ, and puts a new container in its place |
| 02:32:37 | The drill gives up: "Not synchronized after 300 s: service on sql1, trade on sql1" |

## Why

For most programs this is what one wants: a container has nothing of its own, and if its image is outdated a new one is
better. Here a container stands for a server. SQL Server is not in the image, because Ansible installs it later, as on a
real machine. So everything that was installed went away with the old container. The databases are on volumes and were
still there, but nobody was left to open them.

Nothing had to be done wrong for this. `make stop` and `make start` in the evening would have been enough, and it would
have been all four.

## How it was noticed

Only by typing the first page from the top, on a computer without the image. Where the lab was written it had been built
by hand once. The pipeline began without it as well, but its first step needs a single server. So both had one image,
and it never differed.

## What has changed

- The image is built once, before the first server is made: `test_the_image_of_the_servers_is_built_once`.
- A start only starts. If there is a server with this name it stays, whatever has changed since:
  `test_a_start_never_puts_a_new_server_in_the_place_of_an_old_one`. A new one comes only from a command that says so,
  such as `opslab replace …`.
- The empty server was then repaired as the runbook says, with `opslab replace sql1`. That took less than four minutes.
- [The page about a server that does not answer](../runbooks/server-down.md) says how to recognise an empty one.

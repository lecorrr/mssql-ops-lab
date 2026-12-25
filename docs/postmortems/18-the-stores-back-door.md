# 18 The store's back door

Every backup was locked, and the key of the servers may not delete anything. **Each of the four servers could have
deleted all backups all the same**, with one line and without any key.

## What happened

The store is one program with several parts. The part that speaks S3 wants a key, checks what that key may do, and
respects the locks. It gets the files from another part, and that one has an address of its own, without a password. A
`DELETE` was sent there from `sql4`, for a test file with a lock of one day. The answer was 204, and the file was gone.

On the page with the threats stood that somebody who has taken over a server "cannot destroy the backups". It is the
most important sentence on that page, because it is what is left when everything else has failed. It was wrong.

## Why

The threat had been thought of, and the answer had been tested, but only at the front door. SQL Server has to reach the
store, so the store was told to listen on the network. That opened eight ports, and one was meant. Nobody had made a
list.

## How it was noticed

By chance. Making room in the store needs one of its inner parts, and so the question came up who else can talk to that.

## What has changed

- The inner parts listen on 127.0.0.1, where only the store itself hears them. The S3 part has a second port, for new
  keys, and it cannot be bound to another address. It wants to see the store's own certificate now:
  `test_the_second_door_of_the_store_opens_only_for_the_store`.
- `test_every_open_port_is_one_that_we_know` compares what listens in each container with a list. One more port means a
  red test, until somebody has thought about it.
- The new store was attacked with the operator's key as well: delete a locked file, shorten its lock, exchange the lock
  for a weaker one, delete the whole bucket. All of it was refused.

Whoever takes over the store itself, or this computer, still has the files. Against that there is only a second store in
another place.

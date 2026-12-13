# Replay: the original program, given the real blocks of 2009

**Question:** does the program in the selected release, `bitcoin.exe` from v0.1.3, run unmodified and accept
every real Bitcoin block of 2009?

The chain it is given is described in [`CHAIN.json`](CHAIN.json). The verdict of a run is written to
`RESULT.json`; until that file exists, no run has been completed and nothing below is a result.

## The three steps

1. **The chain** (`fetch_chain.py`). The blocks come from the Bitcoin network itself; no explorer or archive is trusted.
   - From full-node peers, every block header from block 0 to the current tip is downloaded and checked here:
     - each links to its parent;
     - each hash meets its target;
     - each target follows the difficulty rule (a retarget every 2016 blocks, with the original off-by-one);
     - each time exceeds the median of the 11 before it.
   - Two more peers are asked whether their best chain and this one coincide. All the peers come from the same
     DNS seeds, so this is a cross-check, not independent testimony; the checks above are what decide.
   - Then the bodies of the 2009 blocks are downloaded: heights 0 to N, where N+1 is the first block stamped 2010
     or later. Each body must carry its checked header, list no transaction twice, and rebuild its merkle root.
     The duplicate rule matters because a repeated transaction list leaves the merkle root unchanged.
   - `fetch_chain.py --check-only` repeats every check on the saved files, offline.
   - So a different set of 2009 blocks could pass only by carrying more proof of work than the whole chain
     since.
2. **The run** (`run_replay.py`, `run_isolated.sh`, `inside_namespace.sh`, `feed_v01.py`).
   - The release's `bitcoin.exe`, `libeay32.dll` and `mingwm10.dll` are extracted from the archive and checked
     against `evidence/manifest-v0.1.3.tsv`.
   - They run under Wine with no change to any byte, inside Linux namespaces: user, network, mount, hostname and
     process.
   - The program is not started until each of these is verified and written to `isolation.txt`:
     - only loopback exists, with no route;
     - outside names do not resolve and an outside address is unreachable;
     - empty `/run` and `/tmp` hide every socket of the host, including WSL's link to Windows.
   - The program looks up four names. Three of those lookups use the result without checking it, so a failure
     crashes it:
     - `chat.freenode.net` (`src/irc.cpp:164`);
     - `www.ipaddressworld.com` and `checkip.dyndns.org` (`src/net.cpp:152`, `:170`), looked up after direct
       connections to two fixed addresses fail;
     - the machine's own name is the fourth.
   - The run's own hosts file points all four at loopback. Nothing answers there; the program logs the failed
     connections and carries on.
   - `feed_v01.py` connects to the program and speaks its January 2009 protocol, read from the release's own
     source. It answers the program's `getblocks` with the list of blocks, and its `getdata` with the blocks,
     unchanged.
3. **The verdict** (`analyse.py`). The answer is "yes" only if every one of these holds:
   - the program's own block file, `datadir/blk0001.dat`, holds exactly the real blocks of heights 0 to N, each
     once and byte-identical;
   - each `new best` line in its `debug.log` names the real block at its height, and every height from 1 to N
     appears. The log shows only part of each hash, so the block file is the decisive check;
   - the binaries run were the released ones, and the blocks given were the checked ones (by sha256);
   - isolation was verified before the program started, and the feeder reported a complete feed.

## What a "yes" shows, and what it does not

A "yes" shows that the January 2009 program, as released, accepts the real chain of 2009 as valid, block by block,
with its own code and its own copy of OpenSSL 0.9.8h.

It does not show behaviour on the 2009 network: one program talking to one feeder is one implementation. The
program runs on Wine, not on 2009 Windows, and the result covers only the blocks it was given.

## Run it yourself

You need:
- Linux or WSL, with unprivileged user namespaces allowed;
- Wine with 32-bit support, Xvfb, Python 3, `unshare` (util-linux) and `ip` (iproute2);
- 7-Zip with its RAR codec, to stage the program from the archive.

Some distributions restrict unprivileged user namespaces by default; Ubuntu 24.04 does through AppArmor. On
WSL with Ubuntu:

```bash
sudo dpkg --add-architecture i386 && sudo apt update && sudo apt install -y wine wine32:i386 xvfb
```

Then, from the repository root (on Windows the scripts call WSL themselves):

```bash
python tools/fetch.py                   # the release archive
python replay/fetch_chain.py            # the chain; writes artifacts/chain/ and replay/CHAIN.json
python replay/fetch_chain.py --check-only
python replay/run_replay.py             # the run and the verdict; writes replay/RESULT.json
python replay/test_replay.py            # tests that need neither Wine nor the network
```

To test the isolation alone, without Wine, set `ISOLATION_ONLY=1` for `inside_namespace.sh`. It stops after
the checks and prints them.

Each run keeps its evidence in `artifacts/replay-<time>/`: the program's `debug.log` and `datadir/`, the feeder's
log, `isolation.txt`, `environment.txt` and `inputs.sha256`. `RESULT.json` gives the sha256 of the block file and
the log, so a copy can be matched to the result.

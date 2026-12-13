#!/usr/bin/env python3
"""Serve the real 2009 blocks to the original client, speaking its own January 2009 wire protocol.

The protocol is read from the release's source (src/net.h, src/main.cpp):
  message   4-byte start f9beb4d9, 12-byte command, 4-byte size, payload (no checksum in this version)
  version   int32 version, uint64 services, int64 time, CAddress (services, 12 reserved, ip, port)
  getblocks CBlockLocator (int32 version, vector of hashes), uint256 hashStop
  inv/getdata vector of CInv (int32 type, uint256 hash); type 2 is a block
  block     the block, serialized exactly as on today's network (header, then the transactions)

The client asks its first full peer for the chain with getblocks; this script answers with inv, then
with each block it is asked for. It never sends anything the client did not ask for, apart from its own
version message, and it changes nothing in the blocks.

Progress is read from the client's own debug.log ("AddToBlockIndex: new best=... height=N").

    python3 replay/feed_v01.py --blocks artifacts/chain/blocks-2009.dat --debug-log RUN/debug.log \
                               --status RUN/feeder-status.json
"""
import argparse
import hashlib
import json
import re
import select
import socket
import struct
import sys
import time

MAGIC = bytes.fromhex('f9beb4d9')
MSG_BLOCK = 2
BEST = re.compile(rb'AddToBlockIndex: new best=([0-9a-f]{14})\s+height=(\d+)')


def dsha(b):
    return hashlib.sha256(hashlib.sha256(b).digest()).digest()


def varint(n):
    if n < 0xfd:
        return bytes([n])
    if n <= 0xffff:
        return b'\xfd' + struct.pack('<H', n)
    return b'\xfe' + struct.pack('<I', n)


def read_varint(b, i):
    x = b[i]
    if x < 0xfd:
        return x, i + 1
    if x == 0xfd:
        return struct.unpack_from('<H', b, i + 1)[0], i + 3
    return struct.unpack_from('<I', b, i + 1)[0], i + 5


def load_blocks(path):
    blocks, i = [], 0
    with open(path, 'rb') as f:
        data = f.read()
    while i < len(data):
        n, = struct.unpack_from('<I', data, i)
        blocks.append(data[i + 4:i + 4 + n])
        i += 4 + n
    return blocks


def caddress(ip, port, services=1):
    return struct.pack('<Q', services) + b'\x00' * 10 + b'\xff\xff' + socket.inet_aton(ip) + struct.pack('>H', port)


class Client:
    def __init__(self, sock, log):
        self.s, self.buf, self.log = sock, b'', log

    def send(self, cmd, payload=b''):
        # No timeout: the program reads when it is ready, and under Wine it can be busy for a long time.
        self.s.settimeout(None)
        self.s.sendall(MAGIC + cmd.encode().ljust(12, b'\x00') + struct.pack('<I', len(payload)) + payload)

    def recv(self, timeout):
        """Next message, or socket.timeout if none arrives within timeout seconds."""
        while True:
            if len(self.buf) >= 20:
                if self.buf[:4] != MAGIC:
                    raise ConnectionError('bad message start from the client')
                n, = struct.unpack_from('<I', self.buf, 16)
                if len(self.buf) >= 20 + n:
                    cmd = self.buf[4:16].rstrip(b'\x00').decode('latin-1')
                    payload, self.buf = self.buf[20:20 + n], self.buf[20 + n:]
                    return cmd, payload
            if not select.select([self.s], [], [], timeout)[0]:
                raise socket.timeout('no message within %s s' % timeout)
            self.s.settimeout(None)
            chunk = self.s.recv(1 << 20)
            if not chunk:
                raise ConnectionError('the client closed the connection')
            self.buf += chunk


class LogWatcher:
    """Reads only what the client appended to debug.log since the last look. Each 'new best' line must
    name the real block at its height (the client logs the first 14 hex digits of the hash)."""

    def __init__(self, path, hashes):
        self.path, self.hashes, self.pos, self.tail = path, hashes, 0, b''
        self.best, self.bad, self.seen = 0, [], 0

    def poll(self):
        try:
            with open(self.path, 'rb') as f:
                f.seek(self.pos)
                new = f.read()
        except OSError:
            return
        self.pos += len(new)
        text = self.tail + new
        cut = text.rfind(b'\n') + 1
        self.tail = text[cut:]
        for m in BEST.finditer(text[:cut]):
            prefix, h = m.group(1).decode(), int(m.group(2))
            self.seen += 1
            if h >= len(self.hashes) or not self.hashes[h].startswith(prefix):
                self.bad.append((h, prefix))
            self.best = max(self.best, h)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--blocks', required=True)
    ap.add_argument('--debug-log', required=True)
    ap.add_argument('--status', required=True)
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8333)
    ap.add_argument('--connect-timeout', type=int, default=600)
    ap.add_argument('--stall', type=int, default=900, help='give up after this many seconds without progress')
    a = ap.parse_args()

    blocks = load_blocks(a.blocks)
    hashes = [dsha(b[:80])[::-1].hex() for b in blocks]
    index = {dsha(b[:80]): h for h, b in enumerate(blocks)}
    last = len(blocks) - 1
    log = open(a.status + '.log', 'a', encoding='utf-8')

    def note(msg):
        line = '%s %s' % (time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), msg)
        print(line, flush=True)
        log.write(line + '\n')
        log.flush()

    note('serving %d blocks, heights 0..%d, last %s' % (len(blocks), last, hashes[last]))
    deadline = time.time() + a.connect_timeout
    while True:
        try:
            sock = socket.create_connection((a.host, a.port), timeout=10)
            break
        except OSError:
            if time.time() > deadline:
                note('the client never listened on %s:%d' % (a.host, a.port))
                return 2
            time.sleep(2)
    note('connected to the client at %s:%d' % (a.host, a.port))
    c = Client(sock, log)
    c.send('version', struct.pack('<iQq', 103, 1, int(time.time())) + caddress(a.host, a.port))

    served = set()
    watch = LogWatcher(a.debug_log, hashes)
    best, progress_at, polled_at, result = 0, time.time(), 0, None
    while result is None:
        try:
            cmd, p = c.recv(timeout=5)
        except socket.timeout:
            cmd = None
        except ConnectionError as e:
            note('connection ended: %s' % e)
            cmd, result = None, 'disconnected'
        if cmd == 'version':
            v, = struct.unpack_from('<i', p, 0)
            note('client version message: version %d' % v)
        elif cmd == 'getblocks':
            n, i = read_varint(p, 4)
            loc = [p[i + 32 * k:i + 32 * (k + 1)] for k in range(n)]
            stop = p[i + 32 * n:i + 32 * n + 32]
            start = next((index[h] for h in loc if h in index), 0)
            invs = []
            for h in range(start + 1, last + 1):
                if dsha(blocks[h][:80]) == stop:
                    break
                invs.append(struct.pack('<I', MSG_BLOCK) + dsha(blocks[h][:80]))
            for k in range(0, len(invs), 1000):
                chunk = invs[k:k + 1000]
                c.send('inv', varint(len(chunk)) + b''.join(chunk))
            note('getblocks from height %d: announced %d blocks' % (start, len(invs)))
        elif cmd == 'getdata':
            n, i = read_varint(p, 0)
            for k in range(n):
                t, = struct.unpack_from('<I', p, i + 36 * k)
                h = p[i + 36 * k + 4:i + 36 * k + 36]
                if t == MSG_BLOCK and h in index:
                    c.send('block', blocks[index[h]])
                    served.add(index[h])
        elif cmd is not None:
            pass                                                # inv, addr, getaddr from the client: nothing to answer

        if time.time() - polled_at < 2 and result is None:
            continue
        polled_at = time.time()
        watch.poll()
        if watch.bad:
            note('the client logged a best block that is not the real one: %s' % watch.bad[:3])
            result = 'mismatch'
        if watch.best > best:
            best, progress_at = watch.best, time.time()
            if best % 1000 == 0 or best == last:
                note('client best height %d' % best)
        if best >= last:
            result = 'complete'
        elif time.time() - progress_at > a.stall:
            note('no progress for %d s at height %d' % (a.stall, best))
            result = 'stalled'

    watch.poll()
    status = {'result': result, 'client_best_height': max(best, watch.best), 'last_height': last,
              'last_hash': hashes[last], 'blocks_served': len(served), 'new_best_lines': watch.seen,
              'new_best_lines_not_matching_the_real_chain': len(watch.bad)}
    with open(a.status, 'w', encoding='utf-8', newline='\n') as w:
        json.dump(status, w, indent=1)
    note('result: %s' % json.dumps(status))
    return 0 if result == 'complete' else 1


if __name__ == '__main__':
    sys.exit(main())

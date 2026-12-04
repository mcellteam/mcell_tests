# xxh64: MCell's XXH64 against xxHash's test vectors

`test.sh` runs `bin/xxh64_test` of the MCell build (source: `mcell/utils/xxh64_test`) on the file
here. It checks `mcell/src4/xxh64.hpp`, the hash of the checksums of a checkpoint's files, written
from xxHash's specification (`doc/xxhash_spec.md` of https://github.com/Cyan4973/xxHash).

- `xxh64_vectors.txt`: xxHash's published XXH64 test vectors (`XSUM_XXH64_testdata` of
  `tests/sanity_test_vectors.h`), one line per length: the hashes, with seed 0 and with seed
  2654435761, of the first 0 to 4160 bytes of xxHash's sanity buffer. Its header names the commit
  they were taken from and the formula of the buffer, which the test program fills itself.
- Each hash is computed four ways: in one call of `xxh64()`, with all bytes in one `update()`,
  byte by byte, and in parts of 1 to 37 bytes with a `digest()` after each part. The parts cross
  the 32-byte stripes at every offset, and the `digest()` between them must not change the result.

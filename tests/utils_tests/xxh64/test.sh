#!/bin/bash

# $1 - xxh64_test
# $2 - test dir (with xxh64_vectors.txt)
# $3 - work dir

mkdir -p $3
cd $3
$1 $2 > out.txt 2>&1
EC=$?
cat out.txt
if [ $EC != 0 ]; then
  echo "ERROR: xxh64_test - hashes differ from xxHash's test vectors, see out.txt."
  exit 1
fi
exit 0

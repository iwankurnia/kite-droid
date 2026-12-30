chmod -f 644 work/data/*.so; docker run --rm --pull never --network none -v "$PWD":/w kite-tests:51612d48f0bc sh -c 'sh /w/scripts/cc.sh; sh /w/scripts/gl.sh' 2>&1 | grep -A3 error | head -20
chmod 444 work/data/libbinder_shim.so work/data/libkite_gl.so

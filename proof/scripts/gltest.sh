docker run --rm --pull never --network none -v "$PWD":/w kite-tests:51612d48f0bc sh /w/scripts/gl.sh 2>&1 | grep -v warning | head
BOX="--device /dev/dri/renderD128 -v $PWD/gl:/gl:ro $X" timeout 30 ./scripts/box.sh bash -c 'python3 /s/props.py /dev/__properties__; ulimit -c 0; timeout 15 /gl/gl_test; echo "exit $?"' 2>&1 | tail -20

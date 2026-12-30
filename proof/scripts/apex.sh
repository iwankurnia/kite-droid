#!/bin/bash
# Unpack every module package into /w/work/apex/<name>
cd /w/work; mkdir -p apex tmp
one() { n=$(basename "$1" .apex); d=tmp/$n; rm -rf $d apex/$n; mkdir -p $d apex/$n; unzip -q -o "$1" -d $d 2>/dev/null
  if [ -f $d/original_apex ]; then mkdir -p $d/o; unzip -q -o $d/original_apex -d $d/o; mv $d/o/apex_payload.img $d/; fi
  if dump.erofs $d/apex_payload.img >/dev/null 2>&1; then fsck.erofs --extract=apex/$n --no-preserve --overwrite $d/apex_payload.img >/dev/null 2>&1; k=erofs; else debugfs -R "rdump / apex/$n" $d/apex_payload.img >/dev/null 2>&1; k=ext4; fi
  rm -rf $d; echo "$n $k $(du -sm apex/$n | cut -f1)MB"; }
export -f one; ls img/system/apex/*.apex | xargs -P 4 -I{} bash -c 'one {}'

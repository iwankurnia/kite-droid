"""hear.py: what the recorded sound files hold."""
import glob,struct,sys
for f in sorted(glob.glob(sys.argv[1] if len(sys.argv)>1 else 'out/sound-*.raw')):
    d=open(f,'rb').read(); s=struct.unpack('<%dh'%(len(d)//2),d[:len(d)//2*2])[::2]; z=sum(1 for i in range(1,len(s)) if s[i-1]<0<=s[i]); print(f,len(s),'frames,',z,'waves, loudest',max(s,default=0))

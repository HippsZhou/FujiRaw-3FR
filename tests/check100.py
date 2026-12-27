from pathlib import Path
import sys,subprocess,tempfile,time,shutil,io
import tifffile as tf
from PIL import Image
from rawbridge import fujiraw as app
import numpy as np
import rawpy
def check(exe,src,lc,retain=None):
    model=app.check_input(src)
    large=model in app.AUTO_MODELS
    sony=model in app.SONY_MODELS
    token='--auto-lc' if lc else '--auto'
    start=time.monotonic()
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
        cmd=[str(exe),token,tmp,str(src.resolve())]
        res=subprocess.run(cmd,timeout=600)
        assert res.returncode==0,(model,res.returncode)
        target,=Path(tmp).glob('*.3FR')
        with tf.TiffFile(target) as t:
            root=t.pages[0]
            modelout=root.tags[272].value
            assert modelout==('X2D II 100C' if large else 'Hasselblad X1D')
            exif=root.tags[34665].value
            if large:
                assert exif['MakerNote']==app.x2dii.HEAD[1590:24694]
                assert root.pages[0].tags[50720].value==((9504,6336) if sony else (11648,8736))
                if sony:
                    with tf.TiffFile(src) as original:
                        old=original.pages[0].tags[34665].value
                        assert exif.get('LensModel')==old.get('LensModel')
                        assert root.pages[0].tags[50719].value==(1204,1250)
                with target.open('rb') as stream:
                    stream.seek(root.dataoffsets[0])
                    with Image.open(io.BytesIO(stream.read(root.databytecounts[0]))) as jpg:
                        jpg.load()
                        assert jpg.size==(3888,2918)
                assert ('_LC' in target.name)==lc
        # Use file-path API for the LibRaw thumbnail test.
        with rawpy.imread(str(target)) as check:
            assert check.raw_image.shape==((8842,11904) if large else (6304,8384))
            if large:
                assert check.raw_image[100:8836:16,132:11780:16].std()>20
                assert len(check.extract_thumb().data)>1000
        print('PASS',model,token,modelout,exif.get('LensModel'),target.stat().st_size,round(time.monotonic()-start,1),flush=True)
        if retain:shutil.copyfile(target,retain)
if __name__=='__main__':
    for i,s in enumerate(sys.argv[2:]):check(Path(sys.argv[1]).resolve(),Path(s),i%2==0)

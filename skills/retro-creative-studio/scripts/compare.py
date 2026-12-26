"""Pair decoded frames of a full-length cut and a matching excerpt, without resampling time."""
from pathlib import Path
from fractions import Fraction
import argparse, csv, hashlib, json, subprocess as sp
def describe(path):
    info=json.loads(sp.check_output(['ffprobe','-v','error','-select_streams','v:0',
      '-show_frames','-show_streams','-show_entries','stream=width,height,time_base,avg_frame_rate,sample_aspect_ratio:frame=best_effort_timestamp',
      '-of','json',str(path)]))
    stream=info['streams'][0]
    tb=Fraction(stream['time_base'])
    pts=[int(f['best_effort_timestamp'])*tb for f in info['frames']]
    if not pts or any(y<=x for x,y in zip(pts,pts[1:])):
        raise ValueError('Нужны возрастающие PTS видео.')
    with path.open('rb') as f:
        stream['sha256']=hashlib.file_digest(f,'sha256').hexdigest()
    stream.update(file=path.name,frames=len(pts))
    return stream,pts
def aspect(stream):
    sar=stream.get('sample_aspect_ratio','1:1')
    sar=Fraction(sar.replace(':','/')) if sar not in ('0:1','N/A') else 1
    return Fraction(stream['width'],stream['height'])*sar
def main():
    a=argparse.ArgumentParser(description='Слева полная версия, справа отрывок. Номера абсолютные, первый кадр равен нулю.')
    a.add_argument('original',type=Path)
    a.add_argument('clip',type=Path)
    a.add_argument('out',type=Path)
    a.add_argument('frames',type=int,nargs='+')
    a.add_argument('--start',type=int,required=True,help='Номер первого кадра отрывка в оригинале')
    a.add_argument('--width',type=int,default=540,help='Ширина одного изображения')
    args=a.parse_args()
    if args.out.exists() or not (32<=args.width<=4096 and args.width%2==0):
        a.error('Выбери новую папку и чётную ширину от 32 до 4096.')
    x,y=args.original,args.clip
    aa,apts=describe(x)
    bb,bpts=describe(y)
    i=args.start
    keys=sorted(set(args.frames))
    if i<0 or i+len(bpts)>len(apts) or keys[0]<i or keys[-1]>=i+len(bpts):
        a.error('Кадры выходят за пределы совпадающего отрезка.')
    if aspect(aa)!=aspect(bb):
        a.error('Пропорции кадра различаются. Сначала определи рамку сравнения.')
    delta=[abs((u-apts[i])-(v-bpts[0])) for u,v in zip(apts[i:],bpts)]
    if max(delta)>Fraction(1,1000):
        a.error('Временные сетки разошлись больше чем на 1 мс. Сопоставь события по отдельности.')
    h=2*round(args.width/aspect(aa)/2)
    if h<2:a.error('Нулевая высота кадра.')
    args.out.mkdir(parents=True,exist_ok=False)
    def branch(which,offset):
        sel='+'.join(f'eq(n,{k-offset})' for k in keys)
        return f"[{which}:v:0]select='{sel}',setpts=N/TB,scale={args.width}:{h}:flags=lanczos,setsar=1[v{which}]"
    graph=';'.join([branch(0,0),branch(1,i),'[v0][v1]hstack=inputs=2:shortest=1[out]'])
    sp.run(['ffmpeg','-nostdin','-v','error','-xerror','-n','-i',str(x),'-i',str(y),'-filter_complex',graph,
            '-map','[out]','-an','-q:v','2','-frames:v',str(len(keys)),'-fps_mode','passthrough',
            str(args.out/'pair-%04d.jpg')],check=True)
    with (args.out/'pairs.csv').open('x',encoding='utf8',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['absolute_frame','absolute_s','clip_frame','clip_s','pair'])
        for n,k in enumerate(keys,1):
            file=args.out/f'pair-{n:04d}.jpg'
            if not file.is_file():raise RuntimeError('Не все пары получены.')
            writer.writerow([k,float(apts[k]-apts[0]),k-i,float(bpts[k-i]-bpts[0]),file.name])
    (args.out/'map.json').write_text(json.dumps(dict(original=aa,clip=bb,clip_start=i,clip_end_exclusive=i+len(bpts),
              max_pts_error_ms=float(max(delta)*1000)),indent=2,ensure_ascii=False),encoding='utf8')
    print(f'{len(keys)} пар. Проверено {len(bpts)} временных отметок.')
if __name__=='__main__':main()

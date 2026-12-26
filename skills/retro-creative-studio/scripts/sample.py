"""Sample a local video at presentation times. Run python3 sample.py --help."""
import argparse, bisect, csv, hashlib, json, math, subprocess
from pathlib import Path

def probe(file, *options):
    return json.loads(subprocess.check_output(
        ['ffprobe','-v','error',*options,'-of','json',str(file)]))

def main():
    parser=argparse.ArgumentParser(description='Кадры из локального видео по секундам от начала видеопотока. Папка должна быть новой.')
    parser.add_argument('video', type=Path)
    parser.add_argument('folder', type=Path)
    parser.add_argument('times', type=float, nargs='+')
    parser.add_argument('--width',type=int,default=800)
    args=parser.parse_args()
    file=args.video.resolve(strict=True)
    if not file.is_file() or args.folder.exists() or not 16<=args.width<=4096:
        parser.error('Укажите локальный файл, новую папку и ширину 16–4096.')
    info=probe(file,'-show_streams','-show_format')
    vs=next(s for s in info['streams'] if s['codec_type']=='video')
    ff=probe(file,'-select_streams','v:0','-show_frames','-show_entries','frame=best_effort_timestamp_time,duration_time')['frames']
    base=float(ff[0]['best_effort_timestamp_time'])
    ts=[float(f['best_effort_timestamp_time'])-base for f in ff]
    if any(b<a for a,b in zip(ts,ts[1:])):
        parser.error('Нарушена последовательность PTS. Проверьте копию вручную.')
    dur=float(ff[-1].get('duration_time',0))
    end=ts[-1]+dur if dur>0 else float(vs.get('duration',ts[-1]+1e-6))
    if any(not math.isfinite(t) or t<0 or t>=end for t in args.times):
        parser.error('Время вне видеоряда.')
    ids=sorted(set(bisect.bisect_right(ts,t+1e-7)-1 for t in args.times))
    filt="select='"+'+'.join('eq(n,'+str(i)+')' for i in ids)+"',scale='min(iw,"+str(args.width)+")':-2:flags=lanczos"
    digest=hashlib.sha256()
    with file.open('rb') as src:
        for buf in iter(lambda:src.read(1024*1024),b''):
            digest.update(buf)
    args.folder.mkdir(parents=True,exist_ok=False)
    subprocess.run(['ffmpeg','-nostdin','-v','error','-n','-i',str(file),'-map','0:v:0','-an','-vf',filt,'-fps_mode','passthrough','-frames:v',str(len(ids)),'-q:v','2',str(args.folder/'still-%04d.jpg')],check=True)
    if len(list(args.folder.glob('still-*.jpg'))) != len(ids):
        raise RuntimeError('Проверьте декодирование и тайм-коды. Папка неполная.')
    with (args.folder/'frames.csv').open('x',encoding='utf-8',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['frame0','seconds','image'])
        for j,i in enumerate(ids,1):
            writer.writerow([i,round(ts[i],6),f'still-{j:04d}.jpg'])
    meta=dict(filename=file.name,sha256=digest.hexdigest(),streams=info['streams'],video_end=end,requested_seconds=args.times)
    (args.folder/'source.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8')
    print(len(ids),'кадров сохранено в',args.folder)

if __name__=='__main__':
    main()

from pathlib import Path
import imageio_ffmpeg as f
import json,subprocess,os
folder=Path(__file__).resolve().parents[1]/".working/video"
os.chdir(folder)
captions=json.loads(Path('captions.json').read_text(encoding='utf8'))
assert len(captions)==30
def ts(t):return f'00:{t//60:02}:{t%60:02},000'
Path('VisitDesk-Live.srt').write_text('\n\n'.join(f'{i+1}\n{ts(6*i)} --> {ts(6*i+6)}\n{text}' for i,(label,text) in enumerate(captions))+'\n',encoding='utf8')
out='VisitDesk-Live.mp4'
# The frame captions are visible by default. Also expose a selectable English track.
filters = (
    "[0:v]fps=12,scale=1600:1000:flags=lanczos,format=yuv420p[base];"
    "color=c=0x48cbd9:s=1600x6:r=12:d=180[line];"
    "[base][line]overlay=x='-W+w*t/180':y=H-6:shortest=1[out]"
)
subprocess.run([
    f.get_ffmpeg_exe(), '-hide_banner', '-loglevel', 'error', '-y',
    '-framerate', '1/6', '-start_number', '1', '-i', 'frames/%02d.png',
    '-i', 'VisitDesk-Live.srt', '-filter_complex', filters,
    '-map', '[out]', '-map', '1:s:0', '-t', '180', '-c:v', 'libx264',
    '-threads', '4', '-preset', 'veryfast', '-crf', '14', '-pix_fmt', 'yuv420p',
    '-c:s', 'mov_text', '-metadata:s:s:0', 'language=eng', '-disposition:s:0', '0',
    '-movflags', '+faststart', out
], check=True)
print(f.count_frames_and_secs(out),Path(out).stat().st_size)
subprocess.run([f.get_ffmpeg_exe(),'-loglevel','error','-y','-i',out,'-vf','fps=1/6,scale=320:200,tile=5x6','-frames:v','1','proof.png'],check=True)

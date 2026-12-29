from pathlib import Path as _HomePath
from PIL import Image, ImageDraw
import subprocess, os, tempfile

root = str(_HomePath.home() / r"AIGC")
src = root + r'\production_workflow\projects\anime_blue_dance\assets\ref_video.mp4'
depth = root + r'\projects\depthref_seedance_01\inputs\source_depth_3x4pad.mp4'
h3 = root + r'\production_workflow\projects\anime_blue_dance\final.mp4'
new = root + r'\projects\depthref_seedance_01\video.mp4'
out = root + r'\projects\depthref_seedance_01\compare_source_depth_h3_seedance.jpg'
out_mp4 = root + r'\projects\depthref_seedance_01\source_depth_seedance_side_by_side.mp4'
times = [0.0, 1.5, 2.5, 4.0, 6.0, 7.0, 9.0, 12.0, 13.9]
W, H = 220, 330
cols = len(times)
head = 34
row_lab = 22
sheet = Image.new('RGB', (cols * W, head + 4 * (H + row_lab)), (18, 20, 24))
d = ImageDraw.Draw(sheet)
d.text((8, 9), 'source RGB / depth control / old local H3 / new Cloud Seedance 2.5 (depth reference)  -  same timestamps', fill=(235, 235, 240))
tmp = tempfile.mkdtemp()

def fit(im):
    im = im.convert('RGB')
    r = min(W / im.width, H / im.height)
    nw, nh = max(1, round(im.width * r)), max(1, round(im.height * r))
    tile = Image.new('RGB', (W, H), (10, 10, 12))
    tile.paste(im.resize((nw, nh), Image.LANCZOS), ((W - nw) // 2, (H - nh) // 2))
    return tile

def grab(video, t, tag):
    p = os.path.join(tmp, f'{tag}_{t}.jpg')
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-ss', str(t), '-i', video, '-frames:v', '1', p], check=True)
    return Image.open(p)

for c, t in enumerate(times):
    x = c * W
    d.text((x + 4, head + 2), f'{t:.1f}s', fill=(255, 220, 120))
    rows = [('src', src), ('depth', depth), ('H3', h3), ('Seed', new)]
    for r, (lab, video) in enumerate(rows):
        y = head + row_lab + r * (H + row_lab)
        d.text((x + 4, y - 13), lab, fill=(150, 200, 255))
        sheet.paste(fit(grab(video, t, lab)), (x, y))
sheet.save(out, quality=92)
print(out)

# Four-panel synchronized review video: source, depth, H3, Seedance.
cmd = ['ffmpeg', '-y', '-v', 'error', '-i', src, '-i', depth, '-i', h3, '-i', new,
       '-filter_complex',
       '[0:v]fps=24,scale=270:405:force_original_aspect_ratio=decrease,pad=280:420:(ow-iw)/2:(oh-ih)/2:black,setpts=PTS-STARTPTS[a];'
       '[1:v]fps=24,scale=280:420:force_original_aspect_ratio=decrease,pad=280:420:(ow-iw)/2:(oh-ih)/2:black,setpts=PTS-STARTPTS[b];'
       '[2:v]fps=24,scale=270:405:force_original_aspect_ratio=decrease,pad=280:420:(ow-iw)/2:(oh-ih)/2:black,setpts=PTS-STARTPTS[c];'
       '[3:v]fps=24,scale=280:420:force_original_aspect_ratio=decrease,pad=280:420:(ow-iw)/2:(oh-ih)/2:black,setpts=PTS-STARTPTS[d];'
       '[a][b][c][d]hstack=inputs=4[out]',
       '-map', '[out]', '-an', '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', out_mp4]
subprocess.run(cmd, check=True)
print(out_mp4)

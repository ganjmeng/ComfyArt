set -eu
ffmpeg -nostdin -v error -threads 2 -i "$1" -filter_complex_threads 2 -filter_complex \
"[0:v]split[a][b];[b]trim=end_frame=1,tpad=stop_mode=clone:stop=143[anchor];[a]trim=end_frame=144[clip];[clip][anchor]blend=all_expr='A+(B-A)*(0.5+0.5*cos(PI*min(1,min(N-1,145-N)/12)))':shortest=1[v]" \
-map '[v]' -an -threads 3 -c:v libx264 -crf 9 -bf 0 -x264-params ipratio=1.0 -pix_fmt yuv420p -movflags +faststart -n "$2"

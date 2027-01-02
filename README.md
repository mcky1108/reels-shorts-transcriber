# 릴스·쇼츠 전사 (Reels & Shorts Transcriber)

인스타 릴스나 유튜브 쇼츠 링크를 붙여넣으면 대본이 나오는 윈도우 프로그램입니다. 받아쓰기는 내 PC에서 하고, API 키도 요금도 없습니다.

![화면](docs/screenshot.png)

[English below](#english)

## 할 수 있는 것

- 릴스·쇼츠 링크를 붙여넣거나 영상 파일을 끌어다 놓으면 바로 전사합니다. 여러 개를 한꺼번에 넣어도 됩니다.
- 한국어 영상은 **화면에 박힌 자막까지 읽어서** 잘못 들은 말을 고칩니다.
- 대본(`.txt`)과 자막 파일(`.srt`)로 저장합니다.
- 지난 전사를 다시 보고, 제목을 바꿀 수 있습니다. 저장된 파일 이름도 함께 바뀝니다.
- 지운 전사는 프로그램 안 휴지통에 모입니다. 거기서 복원하거나 영구 삭제합니다.
- 한국어, 영어, 일본어, 중국어, 스페인어 등 14개 언어를 받아 적습니다.

## 왜 화면 자막을 읽나

소리만 들으면 "개쳐"와 "개처"는 똑같습니다. 화면에는 정답이 적혀 있는 경우가 많고요. 그래서 글자마다 눈으로 헷갈리기 쉬운 정도와 귀로 헷갈리기 쉬운 정도를 같이 따져 고릅니다. 간판이나 효과 글자는 들린 말과 달라서 걸러집니다.

자막이 있는 한국어 릴스 한 편(585자)으로 잰 글자 오류율입니다.

| 방식 | 오류율 |
|---|---|
| 작은 엔진(Transcribe 2 Nano) | 10.9% |
| 큰 엔진(Transcribe 2) | 9.9% |
| 큰 엔진 + 화면 자막 | **4.3%** |

규칙을 다듬을 때 쓴 영상이라 다른 영상에서는 효과가 더 작을 수 있습니다. 발음이 또렷한 한국어 쇼츠 6편에서는 6.7%에서 6.6%로 거의 그대로였습니다.

## 필요한 것

- 윈도우 10 또는 11
- [Python](https://www.python.org/downloads/) 3.12 권장(3.11 이상)
- 메모리 16GB 권장(실행 중 약 3GB 사용), 디스크 약 6GB
- 그래픽카드는 없어도 됩니다. 노트북(Core Ultra 5 125H)에서 76초 영상에 1분쯤 걸렸습니다.
- 화면 자막 읽기는 윈도우에 한국어가 깔려 있어야 합니다. 없으면 소리로만 전사합니다.

## 설치와 실행

1. 이 페이지의 **Code → Download ZIP**으로 받아 압축을 풉니다.
2. `install.bat`을 실행합니다. 받아쓰기 엔진 약 4.3GB를 받습니다.
3. `run.bat`을 실행하면 브라우저에 화면이 열립니다.

창을 닫고 15분이 지나면 저절로 꺼집니다.

## 알아 둘 점

- 로그인하지 않으므로 공개 영상만 됩니다. 유튜브는 10분까지 받습니다.
- 일부러 웃기게 낸 소리나 효과음은 엉뚱하게 적힙니다. 영어는 화면 자막 대조를 하지 않습니다.
- 링크가 갑자기 모두 안 되면 `venv\Scripts\python -m pip install -U yt-dlp`를 실행해 보세요.
- 본인 영상이거나 써도 되는 영상에만 쓰고, 각 서비스의 약관을 지켜 주세요. 인스타그램·유튜브와 관계없는 개인 프로젝트입니다.

## English

A Windows app that turns Instagram Reels and YouTube Shorts links into transcripts. Speech recognition runs on your own PC: no API key, no fees, no GPU needed.

- Paste a link or drop video files. Saves `.txt` and `.srt`.
- 14 languages. For Korean videos it also **reads the captions burned into the picture** and uses them to fix misheard words. On one captioned Korean reel (585 characters, also used while tuning), character error went from 9.9% to 4.3%. On six clearly spoken Korean shorts it barely changed (6.7% to 6.6%).
- Rename past transcripts. Deleted ones go to an in-app trash, where you can restore them or delete them for good.
- The interface is in Korean for now.

**Install:** Windows 10/11, Python 3.12 recommended (3.11+), 16 GB RAM recommended, about 6 GB of disk. Download the ZIP, run `install.bat` (downloads a 4.3 GB model), then `run.bat`.

Public videos only, YouTube up to 10 minutes. Use it on videos you own or have permission to use, and follow each platform's terms. Not affiliated with Instagram or YouTube.

## Credits

- Speech recognition: [Cohere Transcribe 2](https://huggingface.co/CohereLabs/cohere-transcribe-2.0) (Apache 2.0), downloaded from the official repository at install time
- Video download: [yt-dlp](https://github.com/yt-dlp/yt-dlp), audio decoding: [FFmpeg](https://ffmpeg.org) via [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg)
- Caption reading: Windows OCR

Code: [MIT License](LICENSE)

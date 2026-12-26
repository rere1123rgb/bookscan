# 책 스캔 도우미 (bookscan)

> **화면은 한국어만 지원합니다. / This program is available in Korean only.** [English summary](#english)

직접 자른 책을 복합기로 스캔해 PDF 한 권으로 정리하는 무료 윈도우 프로그램입니다. 기울기와 크기를 맞추고, 빈 페이지를 빼고, 빠진 쪽을 알려 줍니다. 윈도우 10/11(64비트)에서 쓸 수 있습니다.

> **시험판(베타)입니다.** 자동 급지(양면) 복합기 한 기종으로만 실물 시험을 했습니다. 다른 스캐너나 문서에서는 다르게 동작할 수 있습니다. 문제가 있으면 [Issues](https://github.com/rere1123rgb/bookscan/issues)에 알려 주세요. 스캔 원본 이미지를 함께 올려 주시면 고치기 쉽습니다(개인정보는 가려 주세요).

![책 스캔 도우미 사용 예](docs/demo.gif)

## 이럴 때 쓰세요

- 책을 직접 잘라 스캔해서 PDF로 만들 때(자가 스캔, 북스캔)
- 스캔한 쪽의 기울기와 크기를 하나하나 손으로 맞추기 번거로울 때
- 빠졌거나 두 번 들어간 쪽이 있는지 확인하고 싶을 때
- 이미 스캔해 둔 이미지를 PDF 한 권으로 정리하고 싶을 때

OCR(글자 인식) PDF를 만드는 기능은 없습니다.

## 다운로드

1. [최신 버전](https://github.com/rere1123rgb/bookscan/releases/latest)에서 `bookscan-날짜.zip`을 받아 압축을 풉니다.
2. `bookscan.exe`를 실행합니다. 바로가기가 필요하면 같은 폴더의 `바로가기 만들기.bat`을 실행합니다.

코드 서명(유료 인증서)이 없는 개인 프로그램이라 처음 실행할 때 "Windows의 PC 보호" 창이 뜰 수 있습니다. **추가 정보 → 실행**을 누르면 됩니다.

사용 방법과 화면 사진: [티스토리](https://you-jam.tistory.com/3) · [네이버 블로그](https://blog.naver.com/rererek1/224495138657)

## 쓸 수 있는 스캐너

- **공유기로 연결한 복합기**: 드라이버 없이 씁니다(eSCL·AirScan·Mopria 지원 기종).
- **USB로 연결한 스캐너·복합기**: 제조사의 Windows 드라이버(WIA)로 씁니다. 양면 스캔은 드라이버마다 다릅니다.
- **목록에 안 보이면**: 복합기를 깨운 뒤 [찾기]를 누르거나, "네트워크 주소 직접 입력…"에 복합기 IP를 넣습니다.

## 자주 묻는 질문

**스캔한 책에서 빠진 쪽을 찾을 수 있나요?**
네. 쪽 번호를 읽어 빠진 쪽과 두 번 들어간 쪽을 알려 줍니다.

**이미 스캔해 둔 이미지도 PDF 한 권으로 만들 수 있나요?**
네. [파일 불러오기]로 넣으면 기울기와 크기를 맞춰 저장합니다.

**스캐너가 '스캔 중'에서 멈춰요.**
복합기에 이전 작업이 걸려 있는 경우입니다. 복합기 화면에서 작업을 취소한 뒤 다시 시도합니다.

**빠진 쪽만 다시 스캔할 수 있나요?**
네. 그 쪽만 다시 넣으면 원래 자리를 찾아 넣습니다. 확실하지 않으면 바꾸지 않습니다.

**인터넷 연결이 필요한가요?**
기본적으로 필요 없습니다. 새 버전을 확인하고 받을 때만 접속하고(끌 수 있음), 그 밖에는 같은 네트워크의 스캐너하고만 통신합니다. PC에서 보내는 정보는 없습니다.

## 알려진 한계

- 흰 배경판 위의 흰 종이는 종이 끝이 화면에 보이지 않아, 인쇄된 내용을 다 감싸는 선으로 종이 영역을 정합니다. 그래서 몇몇 쪽은 내용이 한쪽으로 약간 치우칠 수 있습니다(내용이 잘리지는 않습니다). 양면 스캔이면 뒷면 정보로 바로잡습니다.
- 테두리가 인쇄된 문서는 그 테두리를 종이 끝으로 잡을 수 있습니다. 이런 쪽은 "확인 필요"(빨간 테두리)로 표시되니 [모서리 조정]으로 고쳐 주세요.
- 한 장만 피더에 넣으면 기종에 따라 종이가 걸릴 수 있습니다. 걸리면 앱이 알려 줍니다.

## English

**Korean only. Beta:** tested on real hardware with one duplex-feeder multifunction printer. A free Windows 10/11 (64-bit) desktop app that turns a cut book scanned through a document feeder into one clean PDF. Download the zip from [Releases](https://github.com/rere1123rgb/bookscan/releases/latest), unzip it and run `bookscan.exe`.

- Scans from network scanners that support eSCL (AirScan / Mopria) with no driver, found automatically (Windows-registered devices and mDNS), or from any scanner with a Windows WIA driver (USB or vendor driver). Feeder (duplex where supported) or flatbed.
- Detects the paper area of each page, deskews and crops it, and pads smaller pages on the spine side so every page ends up the same size.
- Auto page orientation (ONNX model), blank-page removal, edge cleanup (per page), sharpening.
- Reads page numbers with OCR and reports missing and duplicate pages.
- Rescan selected pages: feed all or part of the stack again; a page is replaced only when the match is certain (undo available).
- Review problem pages one by one, reorder with drag and drop, cut/copy/paste, rotate, exclude.
- Saves PDF (JPEG quality presets or lossless) and/or PNG. Images already on disk can be loaded instead of scanning.

## 빌드 (Build)

Requirements: Python 3.10 (64-bit).

```powershell
powershell -ExecutionPolicy Bypass -File build_release.ps1
```

Output: `dist\bookscan-<version>.zip`. To run from source instead:

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\pip install --no-deps rapidocr_onnxruntime==1.4.4
.venv\Scripts\python app.py
```

Third-party licenses: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

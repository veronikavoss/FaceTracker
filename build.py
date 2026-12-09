import os
import sys
# OpenBLAS 및 OpenMP 메모리 할당 실패 방지 (Nuitka 모듈 검사 시 크래시 방어)
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"
import shutil
import subprocess
import time

def find_zig_compiler():
    """Nuitka 캐시 또는 시스템 PATH에서 zig.exe 컴파일러 경로 탐색"""
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    nuitka_zig = os.path.join(
        local_app_data,
        r"Nuitka\Nuitka\Cache\downloads\pip\private-2b96c5fc\Lib\site-packages\ziglang\zig.exe"
    )
    if os.path.exists(nuitka_zig):
        return nuitka_zig
    
    which_zig = shutil.which("zig")
    if which_zig:
        return which_zig
    return None

def run_build():
    print("==========================================================")
    print("  FaceTracker & ClickBar - Standalone C-Compilation Build")
    print("==========================================================")

    python_exe = sys.executable
    base_dir = os.path.dirname(os.path.abspath(__file__))
    dist_dir = os.path.join(base_dir, "dist")

    # 0. 기존 빌드 폴더(dist/FaceTracker)에 사용자가 저장한 최신 설정/프로필이 있다면
    #    %APPDATA%\FaceTracker 영구 설정 폴더로 자동 백업/보존하여 빌드 시 초기화 100% 방지!
    appdata = os.environ.get("APPDATA")
    if appdata:
        persistent_cfg_dir = os.path.join(appdata, "FaceTracker")
        os.makedirs(persistent_cfg_dir, exist_ok=True)
        existing_dist_dir = os.path.join(dist_dir, "FaceTracker")
        for cfg_name in ("facetracker_config.json", "clickbar_config.json"):
            dst_cfg = os.path.join(persistent_cfg_dir, cfg_name)
            src_dist_cfg = os.path.join(existing_dist_dir, cfg_name)
            if not os.path.exists(dst_cfg) and os.path.exists(src_dist_cfg):
                try:
                    shutil.copy2(src_dist_cfg, dst_cfg)
                    print(f"[설정 보존] 기존 사용자 설정을 영구 폴더로 안전 이관: {dst_cfg}")
                except Exception as e:
                    print(f"[설정 보존 경고] {cfg_name} 이관 실패: {e}")

    # 1. 이전 빌드 산출물 청소 (실행 중인 FaceTracker/ClickBar가 dist 폴더를 잠그고 있으면 안전하게 안내)
    if os.path.exists(dist_dir):
        print("[1/5] 이전 빌드 폴더(dist) 정리 중...")
        locked_exe = os.path.join(dist_dir, "FaceTracker", "FaceTracker.exe")
        if os.path.exists(locked_exe):
            try:
                with open(locked_exe, "r+b"):
                    pass
            except PermissionError:
                print("[경고] 현재 dist\\FaceTracker\\FaceTracker.exe (또는 ClickBar)가 실행 중이라 덮어쓸 수 없습니다.")
                print("       실행 중인 FaceTracker와 ClickBar를 모두 종료한 뒤 다시 build.py를 실행해 주세요.")
                sys.exit(1)
        try:
            shutil.rmtree(dist_dir)
        except Exception as e:
            print(f"경고: dist 정리 중 일부 파일 잠김 ({e}). 기존 파일 덮어쓰기 모드로 진행.")

    t0_total = time.time()

    # 2. FaceTracker Nuitka C-컴파일 실행
    print("[2/5] FaceTracker.exe Nuitka C-컴파일 진행 중 (1~2분 소요)...")
    cmd_ft = [
        python_exe, "-m", "nuitka",
        "--standalone",
        "--enable-plugin=pyside6",
        "--windows-console-mode=disable",
        "--output-dir=dist",
        "--output-filename=FaceTracker.exe",
        "--windows-icon-from-ico=facetracker.ico",
        "--product-name=Face Tracker",
        "--product-version=1.0.0.0",
        "--file-version=1.0.0.0",
        "--assume-yes-for-downloads",
        "--jobs=1",
        "--low-memory",
        "--nofollow-import-to=tkinter,unittest,pytest,pydoc,sqlite3,IPython,jupyter,matplotlib,scipy,mediapipe,psutil,pynput,PIL,PySide6.QtMultimedia,PySide6.QtNetwork,PySide6.QtPdf,PySide6.QtSvg",
        "--include-module=click_bar",
        "main.py"
    ]

    t0 = time.time()
    env = os.environ.copy()
    env["OPENBLAS_NUM_THREADS"] = "1"
    env["OMP_NUM_THREADS"] = "1"
    env["MKL_NUM_THREADS"] = "1"
    ret_ft = subprocess.run(cmd_ft, cwd=base_dir, env=env)
    if ret_ft.returncode != 0:
        print(f"[오류] FaceTracker Nuitka 컴파일 실패 (종료 코드: {ret_ft.returncode})")
        sys.exit(ret_ft.returncode)
    print(f"[성공] FaceTracker.exe 컴파일 완료 ({time.time() - t0:.1f}초)")

    # 3. 산출물 폴더 찾기
    print("[3/5] 패키징 및 산출물 경로 확인 중...")
    target_dist = os.path.join(dist_dir, "main.dist")
    if not os.path.exists(target_dist):
        alt_dist = os.path.join(dist_dir, "FaceTracker.dist")
        if os.path.exists(alt_dist):
            target_dist = alt_dist
        else:
            final_check = os.path.join(dist_dir, "FaceTracker")
            if os.path.exists(final_check):
                target_dist = final_check

    if not os.path.exists(target_dist):
        print(f"[경고] 생성된 dist 폴더를 찾을 수 없습니다: {target_dist}")
        sys.exit(1)

    # 4. ClickBar.exe 네이티브 GUI 바이너리 C-컴파일
    print("[4/5] ClickBar.exe 단독 실행 바이너리 C-컴파일 중...")
    zig = find_zig_compiler()
    c_src = os.path.join(base_dir, "launcher", "clickbar_launcher.c")
    rc_src = os.path.join(base_dir, "launcher", "clickbar.rc")
    cb_out = os.path.join(target_dist, "ClickBar.exe")

    if zig and os.path.exists(c_src):
        cmd_cb = [zig, "cc", "-target", "x86_64-windows-gnu", c_src, rc_src, "-o", cb_out, "-lshlwapi", "-Wl,--subsystem,windows"]
        ret_cb = subprocess.run(cmd_cb, cwd=base_dir, capture_output=True)
        cb_pdb = os.path.join(target_dist, "ClickBar.pdb")
        if os.path.exists(cb_pdb):
            try:
                os.remove(cb_pdb)
            except Exception:
                pass
        if ret_cb.returncode == 0:
            print(f"  -> ClickBar.exe 단독 실행 바이너리 빌드 완료: {cb_out}")
        else:
            print(f"  -> ClickBar 컴파일 경고: {ret_cb.stderr.decode('utf-8', errors='ignore')}")
    else:
        print("  -> 컴파일러 누락으로 ClickBar 바이너리 생성을 건너뜁니다.")

    # 5. 모델, 사운드 및 아이콘 파일 동봉
    #    (사용자 설정 json 파일은 %APPDATA%\FaceTracker에서 영구 관리하므로 빌드 시 덮어쓰지 않음)
    print("[5/5] 모델, 사운드 및 아이콘 파일 동봉 중...")
    model_src = os.path.join(base_dir, "face_detection_yunet_2023mar.onnx")
    if os.path.exists(model_src):
        shutil.copy2(model_src, target_dist)
        print(f"  -> ONNX 모델 동봉 완료: {model_src}")

    for ico in ["facetracker.ico", "clickbar.ico"]:
        ico_src = os.path.join(base_dir, ico)
        if os.path.exists(ico_src):
            shutil.copy2(ico_src, target_dist)
            print(f"  -> 아이콘 파일 동봉 완료: {ico}")

    click_wav_src = os.path.join(base_dir, "click.wav")
    if os.path.exists(click_wav_src):
        shutil.copy2(click_wav_src, target_dist)
        print(f"  -> 클릭 사운드 파일 동봉 완료: {click_wav_src}")

    final_dist = os.path.join(dist_dir, "FaceTracker")
    if target_dist != final_dist:
        try:
            if os.path.exists(final_dist):
                shutil.rmtree(final_dist)
            os.rename(target_dist, final_dist)
            target_dist = final_dist
        except Exception:
            # 만약 기존 FaceTracker 폴더가 일부 파일 잠금으로 rename 실패 시 파일 단위 덮어쓰기 복사
            shutil.copytree(target_dist, final_dist, dirs_exist_ok=True)
            try:
                shutil.rmtree(target_dist, ignore_errors=True)
            except Exception:
                pass
            target_dist = final_dist

    # 임시 빌드 캐시 정리
    build_cache = os.path.join(dist_dir, "main.build")
    if os.path.exists(build_cache):
        shutil.rmtree(build_cache, ignore_errors=True)

    total_elapsed = time.time() - t0_total
    print("")
    print("==========================================================")
    print(f"  [SUCCESS] 24/7 무중단 C-컴파일 패키징 완벽 준비 완료! ({total_elapsed:.1f}초)")
    print(f"  FaceTracker: {os.path.join(target_dist, 'FaceTracker.exe')}")
    print(f"  ClickBar:    {os.path.join(target_dist, 'ClickBar.exe')}")
    print("==========================================================")

if __name__ == "__main__":
    run_build()

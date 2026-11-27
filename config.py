import json
import os
import sys
import shutil

def get_base_dir():
    """
    실행 파일(Nuitka/PyInstaller) 환경과 일반 스크립트 실행 환경을 자동 감지하여 기준 폴더 반환.
    Nuitka standalone, PyInstaller, 일반 python 실행 모두에서 항상 정확한 실행 폴더 절대 경로를 반환합니다.
    """
    # 1. PyInstaller (sys.frozen) 또는 Nuitka (__compiled__) 환경 감지
    if getattr(sys, 'frozen', False) or hasattr(sys, '__compiled__') or '__compiled__' in globals():
        return os.path.dirname(os.path.abspath(sys.executable))
    
    # 2. sys.executable이 python.exe / pythonw.exe가 아닌 경우 (컴파일된 exe 실행 파일인 경우)
    exe_name = os.path.basename(sys.executable).lower()
    if not exe_name.startswith("python"):
        return os.path.dirname(os.path.abspath(sys.executable))
        
    # 3. 개발 중 .py 직접 실행 환경
    return os.path.dirname(os.path.abspath(__file__))

def get_config_dir():
    """
    사용자 설정 및 프로필을 영구 보존하는 표준 설정 폴더 반환 (%APPDATA%\\FaceTracker).
    - 새로 빌드하거나 프로그램을 업데이트해도 사용자 설정값과 프로필이 절대 초기화되지 않습니다.
    - 실행 폴더에 'portable.flag' 파일이 존재하면 포터블 모드로 실행 폴더를 사용합니다.
    """
    base_dir = get_base_dir()
    if os.path.exists(os.path.join(base_dir, "portable.flag")):
        return base_dir

    appdata = os.environ.get("APPDATA")
    if appdata:
        cfg_dir = os.path.join(appdata, "FaceTracker")
    else:
        cfg_dir = os.path.join(os.path.expanduser("~"), ".facetracker")

    try:
        os.makedirs(cfg_dir, exist_ok=True)
        return cfg_dir
    except Exception:
        return base_dir

CONFIG_FILE = os.path.join(get_config_dir(), "facetracker_config.json")

def _migrate_legacy_config_if_needed():
    """최초 전환 시 기존 실행 폴더(dist/FaceTracker 등)에 있던 설정/프로필을 %APPDATA%\\FaceTracker로 자동 이관"""
    try:
        if os.path.exists(CONFIG_FILE):
            return
        legacy_file = os.path.join(get_base_dir(), "facetracker_config.json")
        if os.path.abspath(legacy_file) != os.path.abspath(CONFIG_FILE) and os.path.exists(legacy_file):
            os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
            shutil.copy2(legacy_file, CONFIG_FILE)
            print(f"[설정 이관] 기존 설정 및 프로필을 영구 폴더로 안전하게 이관했습니다: {CONFIG_FILE}")
    except Exception as e:
        print(f"[설정 이관 경고]: {e}")

_migrate_legacy_config_if_needed()

from typing import Any, Dict

DEFAULT_PROFILE_DATA: Dict[str, Any] = {
    "sensitivity_x": 25,
    "sensitivity_y": 25,
    "motion_threshold": 2,
    "smoothing": 3,
    "acceleration": 5,
    "correction_interval": 5,
    "illumination_threshold": 10.0,
    "spike_threshold": 15.0
}

DEFAULT_CONFIG: Dict[str, Any] = {
    "camera_id": 0,
    "tracking_toggle_key": "f12",  # 활성/비활성 전환 키
    "auto_exposure": True,        # 카메라 자동 노출 활성화
    "lock_fps_low_light": False,  # 수동 노출 고정 여부
    "low_light_compensation": False, # 낮은 빛 보상 활성화 여부 (기본 해제)
    "target_fps": 30,             # 카메라 타겟 FPS 설정
    "camera_backend": "DSHOW",    # 카메라 백엔드 API
    "camera_width": 640,          # 카메라 해상도 가로
    "camera_height": 480,         # 카메라 해상도 세로
    "enable_click_bar": False,    # 머무름 클릭 바 자동 실행 여부
    "close_clickbar_on_exit": True, # 페이스 트래커 종료 시 클릭바도 함께 닫기 여부
    "auto_start_windows": False,  # 윈도우 부팅 시 자동 시작 여부
    "auto_start_tracking": False, # 앱 실행 시 코끝 추적 자동 시작 여부
    "current_profile": "기본",
    "profiles": {
        "기본": DEFAULT_PROFILE_DATA.copy()
    },
    # 기본 프로필 값 복사
    "sensitivity_x": 25,
    "sensitivity_y": 25,
    "motion_threshold": 2,
    "smoothing": 3,
    "acceleration": 5,
    "correction_interval": 5,
    "illumination_threshold": 10.0,
    "spike_threshold": 15.0
}

def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                config = DEFAULT_CONFIG.copy()
                for k, v in DEFAULT_CONFIG.items():
                    if k in loaded:
                        config[k] = loaded[k]
                    elif "yunet" in loaded and isinstance(loaded["yunet"], dict) and k in loaded["yunet"]:
                        config[k] = loaded["yunet"][k]
                
                # profiles 검증 및 보정
                if "profiles" not in config or not isinstance(config["profiles"], dict) or len(config["profiles"]) == 0:
                    config["profiles"] = {"기본": DEFAULT_PROFILE_DATA.copy()}
                if "current_profile" not in config or config["current_profile"] not in config["profiles"]:
                    config["current_profile"] = list(config["profiles"].keys())[0]
                    
                return config
        except Exception as e:
            print(f"설정 로드 중 오류 발생: {e}")
            return DEFAULT_CONFIG.copy()
    return DEFAULT_CONFIG.copy()

def save_config(config):
    """원자적(Atomic) 파일 쓰기를 통해 비정상 종료 시에도 파일 손실 및 0바이트 손상을 방지합니다."""
    temp_file = CONFIG_FILE + ".tmp"
    try:
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=4, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_file, CONFIG_FILE)
    except Exception as e:
        if os.path.exists(temp_file):
            try:
                os.remove(temp_file)
            except Exception:
                pass
        print(f"설정 저장 중 오류 발생: {e}")

def get_current_profile_data(config):
    """현재 슬라이더 설정값을 딕셔너리로 추출"""
    return {
        "sensitivity_x": config.get("sensitivity_x", 27),
        "sensitivity_y": config.get("sensitivity_y", 27),
        "motion_threshold": config.get("motion_threshold", 2),
        "smoothing": config.get("smoothing", 3),
        "acceleration": config.get("acceleration", 5),
        "correction_interval": config.get("correction_interval", 5),
        "illumination_threshold": config.get("illumination_threshold", 10.0),
        "spike_threshold": config.get("spike_threshold", 15.0)
    }

# ========================================================
# Windows OS 프로세스/스레드 우선순위 격상 및 권한 유틸리티
# ========================================================
_kernel32 = None
_shell32 = None
HIGH_PRIORITY_CLASS = 0x00000080
THREAD_PRIORITY_HIGHEST = 2

if sys.platform == "win32":
    try:
        import ctypes
        from ctypes import wintypes
        _kernel32 = ctypes.windll.kernel32
        _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        _kernel32.GetCurrentThread.restype = wintypes.HANDLE
        _kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        _kernel32.SetPriorityClass.restype = wintypes.BOOL
        _kernel32.SetThreadPriority.argtypes = [wintypes.HANDLE, ctypes.c_int]
        _kernel32.SetThreadPriority.restype = wintypes.BOOL
        _shell32 = ctypes.windll.shell32
        _shell32.IsUserAnAdmin.restype = wintypes.BOOL
    except Exception:
        _kernel32 = None
        _shell32 = None

def elevate_process_priority():
    """
    장애인 보조공학 마우스 트래커가 크롬 등 타 앱의 CPU 100% 폭주·응답 없음 상황에서도
    OS 스케줄러에서 절대 밀리지 않도록 프로세스 우선순위를 HIGH_PRIORITY_CLASS로 격상합니다.
    """
    if _kernel32:
        try:
            h_proc = _kernel32.GetCurrentProcess()
            _kernel32.SetPriorityClass(h_proc, HIGH_PRIORITY_CLASS)
        except Exception:
            pass

def set_current_thread_high_priority():
    """현재 스레드(카메라 추적·마우스 제어)의 우선순위를 THREAD_PRIORITY_HIGHEST로 격상합니다."""
    if _kernel32:
        try:
            h_thread = _kernel32.GetCurrentThread()
            _kernel32.SetThreadPriority(h_thread, THREAD_PRIORITY_HIGHEST)
        except Exception:
            pass

def is_running_as_admin() -> bool:
    """현재 프로세스가 관리자 권한(High Integrity, UIPI 돌파 상태)으로 실행 중인지 확인합니다."""
    if _shell32:
        try:
            return bool(_shell32.IsUserAnAdmin())
        except Exception:
            return False
    return False

def trim_process_memory():
    """
    가벼운 Python 가비지 컬렉션만 수행합니다.
    * 중요: 과거 SetProcessWorkingSetSize(-1, -1) 호출은 AI 모델(YuNet) 및 OpenCV 버퍼를
      디스크 가상 메모리로 강제 페이지아웃시켜 외부 앱 부하 시 하드 페이지 폴트(프리징)를
      유발했으므로 완전히 제거하여 물리 RAM 상주 안정성을 100% 보장합니다.
    """
    try:
        import gc
        gc.collect()
    except Exception:
        pass


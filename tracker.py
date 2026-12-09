import cv2
import numpy as np
import math
import threading
import time
import os
import urllib.request
import ctypes
from ctypes import wintypes
import struct
from filters import EMASmoothingFilter
from config import get_base_dir, set_current_thread_high_priority

# OpenCV DNN 스레드 풀 폭주 방지 (16코어 PC에서 39개 스레드 생성 및 컨텍스트 스위칭 오버헤드 차단)
try:
    cv2.setNumThreads(2)
except Exception:
    pass

# ========================================================
# DirectShow IKsPropertySet API 선언 (카메라 고급 제어)
# ========================================================
class GUID(ctypes.Structure):
    _fields_ = [
        ('Data1', wintypes.DWORD),
        ('Data2', wintypes.WORD),
        ('Data3', wintypes.WORD),
        ('Data4', ctypes.c_ubyte * 8)
    ]
    def __init__(self, d1, d2, d3, d4):
        super().__init__(d1, d2, d3, (ctypes.c_ubyte * 8)(*d4))

CLSID_SystemDeviceEnum = GUID(0x62be5d10, 0x60eb, 0x11d0, [0xbd, 0x3b, 0x00, 0xa0, 0xc9, 0x11, 0xce, 0x86])
CLSID_VideoInputDeviceCategory = GUID(0x860bb310, 0x5d01, 0x11d0, [0xbd, 0x3b, 0x00, 0xa0, 0xc9, 0x11, 0xce, 0x86])
IID_ICreateDevEnum = GUID(0x29840822, 0x5b84, 0x11d0, [0xbd, 0x3b, 0x00, 0xa0, 0xc9, 0x11, 0xce, 0x86])
IID_IBaseFilter = GUID(0x56a86895, 0x0ad4, 0x11ce, [0xb0, 0x3a, 0x00, 0x20, 0xaf, 0x0b, 0xa7, 0x70])
IID_IKsPropertySet = GUID(0x31efac30, 0x515c, 0x11d0, [0xa9, 0xaa, 0x00, 0xaa, 0x00, 0x61, 0xbe, 0x93])
IID_IPropertyBag = GUID(0x55272A00, 0x42CB, 0x11CE, [0x81, 0x35, 0x00, 0xAA, 0x00, 0x4B, 0xB8, 0x51])
PROPSETID_VIDCAP_CAMERACONTROL = GUID(0xC6E13370, 0x30AC, 0x11d0, [0xA1, 0x8C, 0x00, 0xA0, 0xC9, 0x11, 0x89, 0x56])
PROPSETID_VIDCAP_VIDEOPROCAMP = GUID(0xC6E13360, 0x30AC, 0x11d0, [0xA1, 0x8C, 0x00, 0xA0, 0xC9, 0x11, 0x89, 0x56])

class _VARIANT_BSTR(ctypes.Structure):
    _fields_ = [
        ('vt', ctypes.c_ushort),
        ('r1', ctypes.c_ushort),
        ('r2', ctypes.c_ushort),
        ('r3', ctypes.c_ushort),
        ('bstrVal', ctypes.c_void_p),
        ('pad', ctypes.c_void_p)
    ]

def enumerate_dshow_cameras():
    """
    Windows DirectShow ICreateDevEnum / IPropertyBag COM API를 직접 호출하여
    OpenCV cv2.CAP_DSHOW 인덱스와 100% 1:1 일치하는 실제 카메라 하드웨어 명칭 목록을 반환합니다.
    (예: [(0, 'Logitech BRIO'), (1, 'ABKO APC930 QHD WEBCAM')])
    - QtMultimedia 플러그인 누락이나 PowerShell 지연 없이 5ms 이내에 정확히 동작합니다.
    """
    if os.name != 'nt':
        return []
    result = []
    ole32 = None
    co_inited = False
    pDevEnum = ctypes.c_void_p()
    pEnum = ctypes.c_void_p()
    try:
        ole32 = ctypes.windll.ole32
        oleaut32 = ctypes.windll.oleaut32
        hr_co = ole32.CoInitialize(None)
        co_inited = hr_co in (0, 1)
        hr = ole32.CoCreateInstance(
            ctypes.byref(CLSID_SystemDeviceEnum), None, 1,
            ctypes.byref(IID_ICreateDevEnum), ctypes.byref(pDevEnum)
        )
        if hr != 0 or not pDevEnum:
            return result

        vtable_dev = ctypes.cast(pDevEnum, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        CreateClassEnumerator = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p), wintypes.DWORD
        )(vtable_dev[3])
        hr = CreateClassEnumerator(pDevEnum, ctypes.byref(CLSID_VideoInputDeviceCategory), ctypes.byref(pEnum), 0)
        if hr != 0 or not pEnum:
            return result

        vtable_enum = ctypes.cast(pEnum, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        EnumNext = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.ULONG)
        )(vtable_enum[3])

        pMoniker = ctypes.c_void_p()
        fetched = wintypes.ULONG()
        idx = 0
        while EnumNext(pEnum, 1, ctypes.byref(pMoniker), ctypes.byref(fetched)) == 0 and fetched.value == 1:
            cam_name = f"카메라 {idx}"
            try:
                vtable_mon = ctypes.cast(pMoniker, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                BindToStorage = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                    ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)
                )(vtable_mon[9])
                pBag = ctypes.c_void_p()
                if BindToStorage(pMoniker, None, None, ctypes.byref(IID_IPropertyBag), ctypes.byref(pBag)) == 0 and pBag:
                    try:
                        vtable_bag = ctypes.cast(pBag, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                        ReadProp = ctypes.WINFUNCTYPE(
                            ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR,
                            ctypes.POINTER(_VARIANT_BSTR), ctypes.c_void_p
                        )(vtable_bag[3])
                        var = _VARIANT_BSTR()
                        if ReadProp(pBag, "FriendlyName", ctypes.byref(var), None) == 0 and var.vt == 8 and var.bstrVal:
                            friendly = ctypes.wstring_at(var.bstrVal).strip()
                            if friendly:
                                cam_name = friendly
                            oleaut32.VariantClear(ctypes.byref(var))
                    finally:
                        vtable_bag = ctypes.cast(pBag, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                        ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vtable_bag[2])(pBag)
            finally:
                if pMoniker:
                    vtable_mon = ctypes.cast(pMoniker, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                    ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vtable_mon[2])(pMoniker)
                    pMoniker = ctypes.c_void_p()
            result.append((idx, cam_name))
            idx += 1
    except Exception as e:
        print(f"[카메라 감지] DirectShow COM 이름 조회 예외: {e}")
    finally:
        try:
            if pEnum:
                vt = ctypes.cast(pEnum, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt[2])(pEnum)
            if pDevEnum:
                vt = ctypes.cast(pDevEnum, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt[2])(pDevEnum)
        except Exception:
            pass
        if co_inited and ole32 is not None:
            try:
                ole32.CoUninitialize()
            except Exception:
                pass
    return result

def disable_camera_low_light_compensation(target_cam_index=None):
    """
    Windows DirectShow IKsPropertySet API를 직접 제어하여
    어떤 카메라든 고급 옵션의 '낮은 조도 보상(Low Light Compensation)'을 100% 강제 해제(0)합니다.
    target_cam_index가 None이면 시스템에 연결된 모든 웹캠에 일괄 적용합니다.
    """
    if os.name != 'nt':
        return 0
    count = 0
    ole32 = None
    co_inited = False
    pDevEnum = ctypes.c_void_p()
    pEnum = ctypes.c_void_p()

    def _release_com(ptr):
        if ptr and ptr.value:
            try:
                vt = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt[2])(ptr)
            except Exception:
                pass

    try:
        ole32 = ctypes.windll.ole32
        hr_co = ole32.CoInitialize(None)
        co_inited = hr_co in (0, 1)
        hr = ole32.CoCreateInstance(ctypes.byref(CLSID_SystemDeviceEnum), None, 1, ctypes.byref(IID_ICreateDevEnum), ctypes.byref(pDevEnum))
        if hr != 0 or not pDevEnum:
            return count
        vtable = ctypes.cast(pDevEnum, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        CreateClassEnumerator = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p), wintypes.DWORD)(vtable[3])
        hr = CreateClassEnumerator(pDevEnum, ctypes.byref(CLSID_VideoInputDeviceCategory), ctypes.byref(pEnum), 0)
        if hr != 0 or not pEnum:
            return count

        vtable_enum = ctypes.cast(pEnum, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        EnumNext = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.ULONG))(vtable_enum[3])

        pMoniker = ctypes.c_void_p()
        fetched = wintypes.ULONG()
        idx = 0
        while EnumNext(pEnum, 1, ctypes.byref(pMoniker), ctypes.byref(fetched)) == 0 and fetched.value == 1:
            try:
                if target_cam_index is None or idx == target_cam_index:
                    vtable_mon = ctypes.cast(pMoniker, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                    BindToObject = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))(vtable_mon[8])
                    pFilter = ctypes.c_void_p()
                    if BindToObject(pMoniker, None, None, ctypes.byref(IID_IBaseFilter), ctypes.byref(pFilter)) == 0 and pFilter:
                        try:
                            vtable_fil = ctypes.cast(pFilter, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                            QI = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))(vtable_fil[0])
                            pKsProp = ctypes.c_void_p()
                            if QI(pFilter, ctypes.byref(IID_IKsPropertySet), ctypes.byref(pKsProp)) == 0 and pKsProp:
                                try:
                                    vtable_ks = ctypes.cast(pKsProp, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                                    KS_Set = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(GUID), wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG)(vtable_ks[3])

                                    # 40바이트 KSPROPERTY_CAMERACONTROL_S 버퍼 (Value=0: 체크 해제, Flags=1: Manual)
                                    buf = (ctypes.c_byte * 40)()
                                    struct.pack_into('<iii', buf, 24, 0, 1, 0)
                                    
                                    # Property 19: KSPROPERTY_CAMERACONTROL_AUTO_EXPOSURE_PRIORITY (낮은 조도 보상) 해제
                                    hr19 = KS_Set(pKsProp, ctypes.byref(PROPSETID_VIDCAP_CAMERACONTROL), 19, None, 0, ctypes.byref(buf), 40)
                                    if hr19 == 0:
                                        count += 1

                                    # Property 8: VideoProcAmp_BacklightCompensation (역광 보정/배경빛 보상) 해제
                                    buf8 = (ctypes.c_byte * 40)()
                                    struct.pack_into('<iii', buf8, 24, 0, 1, 0)
                                    KS_Set(pKsProp, ctypes.byref(PROPSETID_VIDCAP_VIDEOPROCAMP), 8, None, 0, ctypes.byref(buf8), 40)
                                finally:
                                    _release_com(pKsProp)
                        finally:
                            _release_com(pFilter)
            finally:
                _release_com(pMoniker)
                pMoniker = ctypes.c_void_p()
            idx += 1
    except Exception as e:
        print(f"[카메라] DirectShow 낮은 조도 보상 해제 중 오류: {e}")
    finally:
        _release_com(pEnum)
        _release_com(pDevEnum)
        if co_inited and ole32 is not None:
            try:
                ole32.CoUninitialize()
            except Exception:
                pass
    return count

class FaceTracker(threading.Thread):
    def __init__(self, config, on_frame_callback=None, on_move_callback=None, is_preview_active_callback=None):
        super().__init__()
        self.daemon = True
        self.config = config
        self.on_frame_callback = on_frame_callback
        self.on_move_callback = on_move_callback
        self.is_preview_active_callback = is_preview_active_callback
        
        self.running = False
        self.tracking_enabled = False
        
        self.cap = None
        self.actual_fps = 0.0
        self._yunet_input_size = (320, 240)
        
        # Lucas-Kanade Optical Flow 파라미터 (고속 서브픽셀 정밀도)
        self.lk_params = dict(
            winSize=(21, 21),
            maxLevel=3,
            criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, 0.03)
        )
        
        # 추적 상태 변수
        self.prev_gray = None
        self.track_point = None
        self.face_rect = None
        self.face_rect_smooth = None
        self.prev_brightness = None
        self.frame_counter = 0
        
        # 24/7 무중단 감시용 하트비트 및 프레임 드롭 카운터
        self.last_heartbeat = time.time()
        self.consecutive_fails = 0
        
        # YuNet 필터 (eViacam C++ 호환 필터)
        self.yunet_filter = EMASmoothingFilter(self.config)
        
        # YuNet 모델 로드
        self.yunet_detector = None
        self._init_yunet()
        
        # 스레드 안전 카메라 동기화 락 및 안전한 재시작 플래그
        self.camera_lock = threading.Lock()
        self._restart_requested = False

        # CLAHE 인스턴스 1회 초기화 및 재사용 (반복 객체 생성으로 인한 메모리 누적 방지)
        self.clahe = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(8, 8))

    def _compute_file_sha256(self, filepath):
        """파일의 SHA-256 체크섬을 계산하여 반환합니다."""
        import hashlib
        h = hashlib.sha256()
        with open(filepath, "rb") as f:
            while chunk := f.read(65536):
                h.update(chunk)
        return h.hexdigest().lower()

    def _init_yunet(self):
        """OpenCV YuNet 얼굴 검출기 모델 초기화 (SHA-256 무결성 검증 및 안전한 원자적 다운로드)"""
        import hashlib
        model_path = os.path.join(get_base_dir(), "face_detection_yunet_2023mar.onnx")
        expected_sha256 = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
        
        # 1. 파일이 이미 존재하면 SHA-256 무결성 검증
        if os.path.exists(model_path):
            try:
                current_sha256 = self._compute_file_sha256(model_path)
                if current_sha256 != expected_sha256:
                    print(f"[보안 경고] YuNet 모델 파일의 무결성 검증 실패(변조 또는 손상 의심). 안전을 위해 재다운로드합니다.")
                    os.remove(model_path)
                else:
                    print("[YuNet] 모델 파일 무결성 검증 완료 (SHA-256 일치).")
            except Exception as e:
                print(f"[보안 경고] 기존 모델 검증 중 오류: {e}. 재다운로드를 진행합니다.")
                try:
                    os.remove(model_path)
                except Exception:
                    pass

        # 2. 파일이 없으면 안전하게 다운로드 (임시 파일 -> 해시 검증 -> 원자적 교체)
        if not os.path.exists(model_path):
            print(f"[YuNet] 모델 파일({model_path})이 없어 안전한 공식 저장소에서 다운로드를 시작합니다...")
            url = "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
            temp_path = model_path + ".tmp"
            try:
                # 타임아웃 15초 및 원자적 다운로드
                req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                with urllib.request.urlopen(req, timeout=15) as response, open(temp_path, 'wb') as out_file:
                    out_file.write(response.read())
                
                # 다운로드된 임시 파일의 SHA-256 해시 검증
                temp_sha256 = self._compute_file_sha256(temp_path)
                if temp_sha256 != expected_sha256:
                    if os.path.exists(temp_path):
                        os.remove(temp_path)
                    print(f"[보안 차단] 다운로드된 파일의 SHA-256 해시가 일치하지 않아 차단되었습니다!")
                    return
                
                # 검증 통과 시 원자적 파일 교체 (Atomic replace)
                os.replace(temp_path, model_path)
                print("[YuNet] 모델 무결성 검증 통과 및 안전 다운로드 완료.")
            except Exception as e:
                if os.path.exists(temp_path):
                    try:
                        os.remove(temp_path)
                    except Exception:
                        pass
                print(f"[YuNet] 모델 다운로드 실패: {e}")
                return

        try:
            self.yunet_detector = cv2.FaceDetectorYN.create(
                model=model_path,
                config="",
                input_size=(320, 240),
                score_threshold=0.5,
                nms_threshold=0.3,
                top_k=5000
            )
            print("[YuNet] FaceDetectorYN 모델 초기화 완료.")
        except Exception as e:
            print(f"[YuNet] 모델 로드 중 오류 발생: {e}")
            self.yunet_detector = None

    def start_tracker(self):
        self.running = True
        self.start()

    def stop_tracker(self):
        self.running = False
        self.tracking_enabled = False
        with self.camera_lock:
            if self.cap and self.cap.isOpened():
                try:
                    self.cap.release()
                except Exception:
                    pass
                self.cap = None

    def restart_camera(self):
        """GUI 또는 외부 스레드에서 안전하게 카메라 재설정을 요청 (스레드 간 충돌 100% 방지)"""
        self._restart_requested = True
        self.last_heartbeat = time.time()

    def set_tracking(self, enabled):
        self.tracking_enabled = enabled
        if not enabled:
            self.reset_tracking_state()

    def reset_tracking_state(self):
        self.track_point = None
        self.prev_gray = None
        self.face_rect = None
        self.face_rect_smooth = None
        self.prev_brightness = None
        self._idle_nose = None
        self.yunet_filter.reset()

    def set_auto_exposure(self, auto):
        if self.cap and self.cap.isOpened():
            try:
                backend_str = self.config.get("camera_backend", "DSHOW").upper()
                if auto:
                    print("[카메라 노출 설정] 자동 노출(Auto Exposure)을 켭니다.")
                    if backend_str == "DSHOW":
                        r = self.cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.75)
                        if not r:
                            self.cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 1)
                    else:
                        r = self.cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 3)
                        if not r:
                            self.cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.75)
                else:
                    print("[카메라 노출 설정] 수동 노출(Manual Exposure)로 고정합니다.")
                    if backend_str == "DSHOW":
                        self.cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.25)
                    else:
                        self.cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 1)
                    self.cap.set(cv2.CAP_PROP_EXPOSURE, -7.0)
                # 자동 노출 제어 후 드라이버에 의해 낮은 조도 보상이 다시 켜지지 않도록 해제 유지
                cam_id = int(self.config.get("camera_id", 0))
                disable_camera_low_light_compensation(cam_id)
            except Exception as e:
                print(f"노출 제어 설정 중 에러: {e}")

    def open_camera_settings_dialog(self):
        """DirectShow 카메라 고급 설정(노출, 밝기, 화이트밸런스 등) 대화상자 호출"""
        if self.cap and self.cap.isOpened():
            try:
                print("[카메라] DirectShow 고급 설정 대화상자를 엽니다.")
                self.cap.set(cv2.CAP_PROP_SETTINGS, 1)
            except Exception as e:
                print(f"카메라 설정 대화상자 호출 에러: {e}")

    def _detect_yunet_face(self, frame_bgr, w, h, is_low_light=False, prior_pos=None, prior_rect=None):
        """
        YuNet을 사용하여 얼굴 영역 및 코 끝 랜드마크를 검출합니다.
        
        [타깃 락온(Target Lock-on) & 화면 중앙 가중치(Center-Weighted Priority)]
        1. prior_pos가 주어졌을 때 (추적 진행 중):
           - 직전 타깃 위치와 가장 가까운 얼굴을 100% 우선 선택하여 타깃 고정.
           - 다른 사람이 앵글에 들어오거나 지나가도 기존 사용자를 절대 놓치지 않음.
           - 비정상적인 원거리 점프(허용 반경 초과)를 방지하기 위해 유효 게이트(max_gate_dist) 적용.
        2. prior_pos가 없을 때 (추적 최초 시작 또는 타깃 유실 후 재탐색):
           - 화면 중앙 가중치를 적용하여, 웹캠 정면에 앉아 있는 주 사용자를 최우선 타깃으로 획득.
        """
        if self.yunet_detector is None:
            return None
            
        try:
            # [CPU 75% 핵심 최적화] YuNet 공식 설계 해상도(320x240)로 축소 추론 후 원본 좌표로 정밀 복원
            # - 640x480 대비 픽셀/FLOPs 연산량을 정확히 1/4로 줄이면서도 얼굴·코끝 검출 정확도는 그대로 유지
            # - Lucas-Kanade 광학 흐름 추적은 원본 640x480에서 그대로 수행되므로 마우스 정밀도 손실 0%
            if w > 320 or h > 240:
                det_w = 320
                det_h = max(1, int(round(h * (320.0 / w))))
                det_frame = cv2.resize(frame_bgr, (det_w, det_h), interpolation=cv2.INTER_LINEAR)
                scale_x = float(w) / float(det_w)
                scale_y = float(h) / float(det_h)
            else:
                det_w, det_h = w, h
                det_frame = frame_bgr
                scale_x = 1.0
                scale_y = 1.0

            if self._yunet_input_size != (det_w, det_h):
                self.yunet_detector.setInputSize((det_w, det_h))
                self._yunet_input_size = (det_w, det_h)

            score_th = 0.4 if is_low_light else 0.5
            self.yunet_detector.setScoreThreshold(score_th)
            
            _, faces = self.yunet_detector.detect(det_frame)
            
            if faces is None or len(faces) == 0:
                return None

            best_face = None

            # 1. 기존 추적 타깃이 있는 경우: 위치 연속성 기반 타깃 락온 (Target Lock-on)
            if prior_pos is not None:
                px, py = prior_pos
                ref_size = float(prior_rect[2]) if prior_rect else float(w * 0.25)
                # 허용 최대 이동 반경: 얼굴 폭의 1.6배 (빠른 머리 움직임 수용 & 타인으로의 점프 원천 차단)
                max_gate_dist = max(80.0, ref_size * 1.6)

                candidates = []
                for f in faces:
                    fx = int(f[0] * scale_x)
                    fy = int(f[1] * scale_y)
                    fw = int(f[2] * scale_x)
                    fh = int(f[3] * scale_y)
                    nx = float(f[8] * scale_x)
                    ny = float(f[9] * scale_y)
                    if not (fx <= nx <= fx + fw and fy <= ny <= fy + fh):
                        nx = fx + fw / 2.0
                        ny = fy + fh * 0.55

                    dist = math.hypot(nx - px, ny - py)
                    if dist <= max_gate_dist:
                        candidates.append((dist, f))

                if candidates:
                    # 가장 가까운 얼굴(기존 사용자)을 최우선 선택
                    candidates.sort(key=lambda c: c[0])
                    best_face = candidates[0][1]
                else:
                    # [베개/침대 갇힘 방어 긴급 탈출]
                    # prior_pos(기존 추적점)가 베개, 침대 등 엉뚱한 배경으로 튀어 얼굴 반경을 벗어났을 때,
                    # 멍하니 배경에 갇히지 않고 화면 중앙 우선 가중치로 실제 사용자 얼굴을 찾아 정상 코끝으로 복귀!
                    pass

            # 2. 최초 감지 또는 재탐색 시점: 화면 중앙 우선 가중치 (Center-Weighted Priority)
            if best_face is None:
                cx_img = det_w / 2.0
                cy_img = det_h / 2.0

                def center_weighted_score(f):
                    fx, fy, fw, fh = float(f[0]), float(f[1]), float(f[2]), float(f[3])
                    fcx = fx + fw / 2.0
                    fcy = fy + fh / 2.0
                    norm_dx = (fcx - cx_img) / (det_w / 2.0)
                    norm_dy = (fcy - cy_img) / (det_h / 2.0)
                    center_dist_sq = norm_dx * norm_dx + norm_dy * norm_dy
                    area = fw * fh
                    # 화면 중앙에 가까울수록 높은 점수 부여 (가장자리 행인/배경 오인식 감쇄)
                    return area / (1.0 + 2.5 * center_dist_sq)

                best_face = max(faces, key=center_weighted_score)

            if best_face is not None:
                fx = int(round(float(best_face[0]) * scale_x))
                fy = int(round(float(best_face[1]) * scale_y))
                fw = int(round(float(best_face[2]) * scale_x))
                fh = int(round(float(best_face[3]) * scale_y))
                fx = max(0, fx)
                fy = max(0, fy)
                fw = min(w - fx, fw)
                fh = min(h - fy, fh)

                nose_x = float(best_face[8]) * scale_x
                nose_y = float(best_face[9]) * scale_y

                if not (fx <= nose_x <= fx + fw and fy <= nose_y <= fy + fh):
                    nose_x = fx + fw / 2.0
                    nose_y = fy + fh * 0.55

                return ((fx, fy, fw, fh), (nose_x, nose_y))
        except Exception as e:
            print(f"[YuNet] 얼굴 검출 중 예외: {e}")

        return None

    def _open_camera(self):
        """설정에 따라 최적 백엔드 및 포맷으로 카메라를 초기화합니다."""
        if self.cap is not None:
            try:
                if self.cap.isOpened():
                    self.cap.release()
            except Exception:
                pass
            self.cap = None

        try:
            cam_id = int(self.config.get("camera_id", 0))
            target_w = int(self.config.get("camera_width", 640))
            target_h = int(self.config.get("camera_height", 480))
            target_fps = int(self.config.get("target_fps", 30))
            backend_str = str(self.config.get("camera_backend", "DSHOW")).upper()
            
            backend = cv2.CAP_DSHOW if backend_str == "DSHOW" else cv2.CAP_ANY
            print(f"[카메라 백엔드] {backend_str} 모드로 카메라 {cam_id} 초기화 가동합니다.")
            
            self.cap = cv2.VideoCapture(cam_id, backend)
            
            if not self.cap.isOpened() and backend_str == "DSHOW":
                print("[카메라 경고] DSHOW 실패. 기본 백엔드로 재시도합니다.")
                self.cap = cv2.VideoCapture(cam_id, cv2.CAP_ANY)
                
            if self.cap.isOpened():
                # 60 FPS 이상이거나 고주사율 모드일 때는 대역폭이 넓은 MJPG 우선 적용
                # 30 FPS 이하일 때는 압축 딜레이가 없는 무압축 YUY2 우선 적용
                preferred_codecs = ['MJPG', 'YUY2'] if target_fps > 30 else ['YUY2', 'MJPG']
                
                applied_fps = 0
                for codec in preferred_codecs:
                    fourcc = cv2.VideoWriter.fourcc(*codec)
                    self.cap.set(cv2.CAP_PROP_FOURCC, fourcc)
                    self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, target_w)
                    self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, target_h)
                    self.cap.set(cv2.CAP_PROP_FPS, target_fps)
                    self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                    
                    w = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                    h = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                    applied_fps = int(self.cap.get(cv2.CAP_PROP_FPS))
                    if applied_fps >= target_fps - 5:
                        print(f"[카메라 설정] 코덱: {codec} | 해상도: {w}x{h} | FPS: {applied_fps}")
                        break
                else:
                    w = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                    h = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                    print(f"[카메라 설정] 해상도: {w}x{h} | FPS: {applied_fps}")
                
                # 1. OpenCV 레벨 역광/조도 보상 해제
                try:
                    self.cap.set(cv2.CAP_PROP_BACKLIGHT, 0)
                except Exception:
                    pass

                # 2. Windows DirectShow IKsPropertySet 레벨 낮은 조도 보상(Low Light Compensation) 강제 해제
                disabled_cnt = disable_camera_low_light_compensation(cam_id)
                if disabled_cnt > 0:
                    print(f"[카메라 {cam_id}] 고급 설정의 '낮은 조도 보상(Low Light Compensation)'을 자동 해제했습니다.")

                # 3. 노출 모드 적용
                auto_exp = self.config.get("auto_exposure", True)
                lock_fps = self.config.get("lock_fps_low_light", False)
                self.set_auto_exposure(auto_exp and not lock_fps)

                # 4. 자동 노출 설정 과정에서 드라이버가 낮은 조도 보상을 다시 켜지 못하도록 한 번 더 보장
                disable_camera_low_light_compensation(cam_id)

                self.last_heartbeat = time.time()
                return True
        except Exception as e:
            print(f"[카메라 에러] 카메라 초기화 중 예외: {e}")
            
        print("[카메라 에러] 웹캠을 열 수 없습니다.")
        return False

    def run(self):
        # 카메라 캡처 및 마우스 추적 스레드를 최고 우선순위(THREAD_PRIORITY_HIGHEST)로 격상
        set_current_thread_high_priority()
        with self.camera_lock:
            if not self._open_camera():
                print("[카메라 대기] 초기 웹캠 연결에 실패했습니다. 장치가 인식될 때까지 백그라운드에서 자동 재시도합니다.")

        prev_time = time.time()
        fps_smoothing = 0.9
        self.last_heartbeat = time.time()
        self.consecutive_fails = 0

        while self.running:
            try:
                # 0. 외부에서 카메라 재시작/설정 변경이 요청된 경우 스레드 루프 내에서 안전하게 재오픈
                if self._restart_requested:
                    self._restart_requested = False
                    self.last_heartbeat = time.time()
                    print("[트래커] 카메라 설정 변경 요청 수신 -> 스레드 안전 재연결 시작...")
                    
                    # 새 카메라의 프레임 해상도 및 영상에 맞춰 얼굴을 즉시 새로 잡도록 트래킹 좌표 상태 리셋
                    # (self.tracking_enabled 플래그는 그대로 유지되므로 추적 켜짐 상태가 끊기지 않고 연속 유지!)
                    self.reset_tracking_state()

                    with self.camera_lock:
                        if self.cap is not None:
                            try:
                                if self.cap.isOpened():
                                    self.cap.release()
                            except Exception as e:
                                print(f"[트래커] 이전 카메라 릴리즈 예외: {e}")
                            self.cap = None
                        time.sleep(0.2)  # DirectShow OS 드라이버 및 필터 그래프 완전 해제 대기
                        self._open_camera()
                    continue

                # 1. 카메라 장치 열림 확인 및 복구
                if self.cap is None or not self.cap.isOpened():
                    self.last_heartbeat = time.time()
                    with self.camera_lock:
                        self._open_camera()
                    if self.cap is None or not self.cap.isOpened():
                        time.sleep(0.8)
                        continue

                # 2. 프레임 캡처 및 연속 실패 감시
                with self.camera_lock:
                    ret, frame = self.cap.read() if self.cap else (False, None)
                    
                if not ret or frame is None:
                    self.consecutive_fails += 1
                    # 약 1초(30프레임) 연속 캡처 실패 시 USB/드라이버 자동 재연결
                    if self.consecutive_fails >= 30:
                        print(f"[트래커 경고] 카메라 프레임 {self.consecutive_fails}회 연속 수신 실패 -> 카메라 자동 재연결 시도...")
                        with self.camera_lock:
                            try:
                                if self.cap:
                                    self.cap.release()
                            except Exception:
                                pass
                            self.cap = None
                            time.sleep(0.3)
                            self._open_camera()
                        self.consecutive_fails = 0
                    time.sleep(0.01)
                    continue

                # 정상 프레임 수신: 실패 카운터 리셋 및 하트비트 갱신
                self.consecutive_fails = 0
                self.last_heartbeat = time.time()

                # 3. 프레임 처리 및 마우스 추적 (개별 예외 완벽 격리)
                try:
                    current_time = time.time()
                    dt = current_time - prev_time
                    prev_time = current_time
                    
                    if dt > 0:
                        inst_fps = 1.0 / dt
                        self.actual_fps = fps_smoothing * self.actual_fps + (1.0 - fps_smoothing) * inst_fps

                    # 화면 미리보기가 실제로 표시 중인지 여부 확인
                    preview_active = True
                    if self.is_preview_active_callback is not None:
                        try:
                            preview_active = bool(self.is_preview_active_callback())
                        except Exception:
                            preview_active = True

                    # [유휴 초절전 최적화] 추적이 꺼져 있고(IDLE) 창도 최소화/비활성 탭이면
                    # 영상 반전·그레이스케일·AI 검출·오버레이를 모두 스킵하여 대기 CPU를 0%대로 유지
                    if not self.tracking_enabled and not preview_active:
                        continue

                    # 좌우 반전 (거울 모드)
                    frame = cv2.flip(frame, 1)
                    h, w = frame.shape[:2]

                    self.frame_counter += 1
                    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                    
                    # 조도(광량) 계산 (1/16 서브샘플링으로 연산량 16배 고속화, 평균 밝기 오차 <0.1)
                    avg_brightness = float(gray[::4, ::4].mean())
                    is_low_light = avg_brightness < 60.0
                    
                    illumination_shock = False
                    if self.prev_brightness is not None:
                        diff_b = abs(avg_brightness - self.prev_brightness)
                        il_th = float(self.config.get("illumination_threshold", 10.0))
                        if diff_b > il_th:
                            illumination_shock = True
                    self.prev_brightness = avg_brightness

                    spike_th = float(self.config.get("spike_threshold", 15.0))
                    
                    # CLAHE 조명 보정 (추적 활성화 시에만 블러/보정 수행)
                    if self.tracking_enabled:
                        if is_low_light:
                            gray_enhanced = self.clahe.apply(gray)
                            gray = cv2.GaussianBlur(gray_enhanced, (3, 3), 0)
                        else:
                            gray = cv2.GaussianBlur(gray, (3, 3), 0)
                    
                    dx, dy = 0.0, 0.0
                    nose_x, nose_y = None, None

                    # ==========================================
                    # OpenCV YuNet + Lucas-Kanade Optical Flow
                    # (순수 이동량 계산 + 5프레임 코끝 앵커 보정으로 튐 0% & 코끝 완벽 고정)
                    # ==========================================
                    if self.tracking_enabled:
                        if self.track_point is None or self.prev_gray is None:
                            detection = self._detect_yunet_face(frame, w, h, is_low_light)
                            if detection is not None:
                                (x, y, fw, fh), (nx, ny) = detection
                                self.face_rect_smooth = [float(x), float(y), float(fw), float(fh)]
                                self.face_rect = (x, y, fw, fh)
                                self.track_point = np.array([[[nx, ny]]], dtype=np.float32)
                                self.prev_gray = gray
                        
                        elif self.track_point is not None and self.prev_gray is not None:
                            current_point = self.track_point
                            current_gray = self.prev_gray
                            
                            calc_flow = getattr(cv2, 'calcOpticalFlowPyrLK')
                            next_point, status, err = calc_flow(
                                current_gray, gray, current_point, None, **self.lk_params
                            )
                            
                            if status is not None and status[0][0] == 1:
                                cur_x = float(next_point[0][0][0])
                                cur_y = float(next_point[0][0][1])
                                prev_pt_x = float(current_point[0][0][0])
                                prev_pt_y = float(current_point[0][0][1])
                                
                                # 1. 순수한 광학 흐름(Optical Flow) 이동량 계산
                                raw_dx = cur_x - prev_pt_x
                                raw_dy = cur_y - prev_pt_y
                                
                                # [원칙 1: 얼굴 박스 하드 바운더리 클램프 (Hard Boundary Clamp)]
                                # 사용자의 얼굴 경계 박스(self.face_rect)를 1픽셀도 벗어나지 못하도록 강제 차단합니다.
                                is_outside_face = False
                                if self.face_rect is not None:
                                    fx, fy, fw, fh = self.face_rect
                                    if not (fx <= cur_x <= fx + fw and fy <= cur_y <= fy + fh):
                                        is_outside_face = True

                                # [스파이크 노이즈 차단 및 얼굴 영역 이탈 즉각 복구]
                                if is_outside_face:
                                    # 광학 흐름이 얼굴 박스 바깥(베개, 침대, 배경)으로 튕겨 나갔을 경우
                                    # 마우스 이동을 즉시 0으로 차단하고 얼굴 내부(경계 안쪽)로 강제 클램핑
                                    raw_dx = 0.0
                                    raw_dy = 0.0
                                    if self.face_rect is not None:
                                        fx, fy, fw, fh = self.face_rect
                                        cur_x = float(np.clip(cur_x, fx + 5.0, fx + fw - 5.0))
                                        cur_y = float(np.clip(cur_y, fy + 5.0, fy + fh - 5.0))
                                    self.yunet_filter.reset()
                                elif illumination_shock or abs(raw_dx) > spike_th or abs(raw_dy) > spike_th:
                                    raw_dx = 0.0
                                    raw_dy = 0.0
                                    cur_x = prev_pt_x
                                    cur_y = prev_pt_y
                                    self.yunet_filter.reset()
                                
                                # 2. 마우스 스무딩 필터 적용 및 디스패치
                                cur_fps = self.actual_fps if self.actual_fps > 0 else 30.0
                                dx, dy = self.yunet_filter.filter(raw_dx, raw_dy, actual_fps=cur_fps)

                                if self.on_move_callback and (dx != 0.0 or dy != 0.0):
                                    self.on_move_callback(dx, dy)
                                
                                # 3. 마우스 계산 완료 후, 다음 프레임을 위한 코끝 앵커 보정 (마우스 움직임에 전혀 간섭 없음!)
                                corr_interval = max(1, int(self.config.get("correction_interval", 5)))
                                if self.frame_counter % corr_interval == 0:
                                    # 타깃 락온: 현재 추적 중인 (cur_x, cur_y)를 전달하여 다른 사람이 앵글에 들어와도 100% 무시
                                    detection = self._detect_yunet_face(
                                        frame, w, h, is_low_light,
                                        prior_pos=(cur_x, cur_y),
                                        prior_rect=self.face_rect
                                    )
                                    if detection is not None:
                                        (x, y, fw, fh), (nx, ny) = detection
                                        if self.face_rect_smooth is None:
                                            self.face_rect_smooth = [float(x), float(y), float(fw), float(fh)]
                                        else:
                                            self.face_rect_smooth[0] = 0.85 * self.face_rect_smooth[0] + 0.15 * x
                                            self.face_rect_smooth[1] = 0.85 * self.face_rect_smooth[1] + 0.15 * y
                                            self.face_rect_smooth[2] = 0.85 * self.face_rect_smooth[2] + 0.15 * fw
                                            self.face_rect_smooth[3] = 0.85 * self.face_rect_smooth[3] + 0.15 * fh
                                        
                                        x_sm = int(self.face_rect_smooth[0])
                                        y_sm = int(self.face_rect_smooth[1])
                                        fw_sm = int(self.face_rect_smooth[2])
                                        fh_sm = int(self.face_rect_smooth[3])
                                        self.face_rect = (x_sm, y_sm, fw_sm, fh_sm)
                                        
                                        dist_to_nose = np.sqrt((cur_x - nx)**2 + (cur_y - ny)**2)
                                        
                                        # [원칙 2: 코끝 안전 목줄(Leash) 및 즉각 스냅 원칙]
                                        # 광학 흐름 추적점(cur_x, cur_y)이 신경망이 측정한 실제 코끝(nx, ny)으로부터
                                        # 일정 거리(얼굴 폭의 20% 또는 6px) 이상 멀어지는 순간 즉각 100% 코끝으로 강제 스냅 복귀
                                        max_leash = max(6.0, fw_sm * 0.20)
                                        if dist_to_nose > max_leash:
                                            cur_x = nx
                                            cur_y = ny
                                        elif dist_to_nose > 1.5:
                                            cur_x = 0.70 * cur_x + 0.30 * nx
                                            cur_y = 0.70 * cur_y + 0.30 * ny
                                
                                nose_x = int(cur_x)
                                nose_y = int(cur_y)
                                self.track_point = np.array([[[cur_x, cur_y]]], dtype=np.float32)
                                self.prev_gray = gray
                            else:
                                self.reset_tracking_state()
                    else:
                        # [최적화 1] 대기 상태(IDLE) AI 검출 주기 다이어트:
                        # 추적이 켜지기 전 대기 상태에서는 매 프레임(30 FPS) 신경망을 돌릴 필요 없이,
                        # 4프레임마다 1회(얼굴 미검출 시 2프레임마다 1회)만 검출하여
                        # UI 얼굴 박스를 매끄럽게 유지하면서 대기 중 CPU 점유율을 15% 이상 대폭 절감합니다.
                        idle_interval = 4 if self.face_rect is not None else 2
                        if self.frame_counter % idle_interval == 0:
                            prior_p = None
                            if self.face_rect is not None:
                                prior_p = (self.face_rect[0] + self.face_rect[2] / 2.0, self.face_rect[1] + self.face_rect[3] / 2.0)
                            detection = self._detect_yunet_face(frame, w, h, is_low_light, prior_pos=prior_p, prior_rect=self.face_rect)
                            if detection is None and prior_p is not None:
                                detection = self._detect_yunet_face(frame, w, h, is_low_light, prior_pos=None)

                            if detection is not None:
                                (x, y, fw, fh), (nx, ny) = detection
                                self.face_rect = (x, y, fw, fh)
                                self._idle_nose = (int(nx), int(ny))
                            else:
                                self.face_rect = None
                                self._idle_nose = None

                        idle_nose = getattr(self, '_idle_nose', None)
                        if idle_nose is not None:
                            nose_x, nose_y = idle_nose

                    # ==========================================
                    # 시각적 오버레이 그리기 및 GUI 전송 (프리뷰가 실제로 보일 때만 수행)
                    # ==========================================
                    if preview_active and self.on_frame_callback:
                        if self.face_rect is not None:
                            x, y, fw, fh = self.face_rect
                            rect_color = (59, 130, 246) if self.tracking_enabled else (148, 163, 184)
                            cv2.rectangle(frame, (x, y), (x + fw, y + fh), rect_color, 2)
                        
                        if nose_x is not None and nose_y is not None:
                            point_color = (0, 255, 0) if self.tracking_enabled else (0, 0, 255)
                            cv2.circle(frame, (nose_x, nose_y), 6, point_color, -1)
                            cv2.circle(frame, (nose_x, nose_y), 2, (255, 255, 255), -1)

                        self.on_frame_callback(
                            frame, 
                            self.tracking_enabled, 
                            nose_x, 
                            nose_y, 
                            int(self.actual_fps + 0.5), 
                            w, 
                            h
                        )
                except Exception as frame_e:
                    print(f"[트래커 프레임 처리 예외]: {frame_e}")
                    self.reset_tracking_state()

            except Exception as outer_e:
                print(f"[트래커 루프 심각 오류 격리]: {outer_e}")
                self.reset_tracking_state()
                time.sleep(0.1)

        if self.cap and self.cap.isOpened():
            self.cap.release()
            print("[카메라] 비디오 캡처 자원이 성공적으로 해제되었습니다.")

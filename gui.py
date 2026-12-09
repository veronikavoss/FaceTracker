import os
import sys
import subprocess
from PySide6.QtCore import Qt, QPoint, Signal, Slot, QTimer, QEvent
from PySide6.QtGui import QImage, QPixmap, QColor, QIcon
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QSlider, QComboBox, QCheckBox, QFrame, QStackedWidget,
    QGraphicsDropShadowEffect, QSizePolicy, QScrollArea, QGridLayout,
    QDialog, QLineEdit, QMessageBox, QStackedLayout
)
import config

REG_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
REG_APP_NAME = "FaceTracker"
OLD_REG_APP_NAME = "EnableViaCam_FaceTracker"
TASK_SCHEDULER_NAME = "FaceTracker_AutoStart_Elevated"
CLICKBAR_MUTEX_NAME = "Local\\FaceTracker_ClickBar_SingleInstance_Mutex"
CLICKBAR_SHUTDOWN_EVENT_NAME = "Local\\FaceTracker_ClickBar_Shutdown_Event"

def is_standalone_exe() -> bool:
    """현재 프로세스가 Nuitka/PyInstaller 등으로 컴파일된 독립 실행 파일인지 여부"""
    if getattr(sys, 'frozen', False) or hasattr(sys, '__compiled__') or '__compiled__' in globals():
        return True
    exe_name = os.path.basename(sys.executable).lower()
    return not exe_name.startswith("python")

def get_auto_start_target():
    """현재 실행 파일 기준 (실행 경로, 인자 문자열, 작업 폴더) 반환"""
    base_dir = config.get_base_dir()
    if is_standalone_exe():
        exe_file = os.path.join(base_dir, "FaceTracker.exe")
        target_exe = exe_file if os.path.exists(exe_file) else os.path.abspath(sys.executable)
        return target_exe, "", base_dir
    else:
        main_py = os.path.abspath(os.path.join(base_dir, "main.py"))
        py_dir = os.path.dirname(sys.executable)
        pyw = os.path.join(py_dir, "pythonw.exe")
        exe_to_use = pyw if os.path.exists(pyw) else sys.executable
        return exe_to_use, f'"{main_py}"', base_dir

def _cleanup_legacy_registry_run():
    """과거 레지스트리 Run 항목 제거 (작업 스케줄러와의 중복 실행 원천 차단)"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            for name in (REG_APP_NAME, OLD_REG_APP_NAME):
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
    except Exception:
        pass

def _is_legacy_registry_registered() -> bool:
    """과거 레지스트리 Run 항목 존재 여부"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_RUN_KEY, 0, winreg.KEY_READ) as key:
            for name in (REG_APP_NAME, OLD_REG_APP_NAME):
                try:
                    val, _ = winreg.QueryValueEx(key, name)
                    if val:
                        return True
                except FileNotFoundError:
                    pass
        return False
    except Exception:
        return False

def is_task_scheduler_registered() -> bool:
    """Windows 작업 스케줄러에 최고 수준 권한 자동 실행 작업이 등록되어 있는지 확인"""
    if sys.platform != "win32":
        return False
    try:
        flags = subprocess.CREATE_NO_WINDOW
        res = subprocess.run(
            ["schtasks.exe", "/Query", "/TN", TASK_SCHEDULER_NAME],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3.0,
            creationflags=flags
        )
        return res.returncode == 0
    except Exception:
        return False

def is_auto_start_windows_registered() -> bool:
    """Windows 시작 프로그램(작업 스케줄러 최고 권한 작업 또는 기존 레지스트리) 등록 여부 검사"""
    return is_task_scheduler_registered() or _is_legacy_registry_registered()

def _build_task_scheduler_xml(exe_path: str, args: str, working_dir: str) -> str:
    """부팅/로그온 시 UAC 팝업 없이 최고 권한(High Integrity)으로 실행되는 작업 스케줄러 XML 생성"""
    from xml.sax.saxutils import escape
    args_xml = f"      <Arguments>{escape(args)}</Arguments>\n" if args else ""
    return (
        '<?xml version="1.0" encoding="UTF-16"?>\n'
        '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
        '  <RegistrationInfo>\n'
        '    <Description>FaceTracker Assistive Head Mouse (UIPI-Safe Elevated Auto-Start)</Description>\n'
        '  </RegistrationInfo>\n'
        '  <Triggers>\n'
        '    <LogonTrigger>\n'
        '      <Enabled>true</Enabled>\n'
        '    </LogonTrigger>\n'
        '  </Triggers>\n'
        '  <Principals>\n'
        '    <Principal id="Author">\n'
        '      <LogonType>InteractiveToken</LogonType>\n'
        '      <RunLevel>HighestAvailable</RunLevel>\n'
        '    </Principal>\n'
        '  </Principals>\n'
        '  <Settings>\n'
        '    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\n'
        '    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\n'
        '    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\n'
        '    <AllowHardTerminate>true</AllowHardTerminate>\n'
        '    <StartWhenAvailable>true</StartWhenAvailable>\n'
        '    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>\n'
        '    <IdleSettings>\n'
        '      <StopOnIdleEnd>false</StopOnIdleEnd>\n'
        '      <RestartOnIdle>false</RestartOnIdle>\n'
        '    </IdleSettings>\n'
        '    <AllowStartOnDemand>true</AllowStartOnDemand>\n'
        '    <Enabled>true</Enabled>\n'
        '    <Hidden>false</Hidden>\n'
        '    <RunOnlyIfIdle>false</RunOnlyIfIdle>\n'
        '    <WakeToRun>false</WakeToRun>\n'
        '    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>\n'
        '    <Priority>4</Priority>\n'
        '  </Settings>\n'
        '  <Actions Context="Author">\n'
        '    <Exec>\n'
        f'      <Command>{escape(exe_path)}</Command>\n'
        f'{args_xml}'
        f'      <WorkingDirectory>{escape(working_dir)}</WorkingDirectory>\n'
        '    </Exec>\n'
        '  </Actions>\n'
        '</Task>\n'
    )

def _run_schtasks_elevated(params: str) -> bool:
    """비관리자 상태에서 1회 UAC 승인을 거쳐 schtasks.exe 실행 후 완료 대기"""
    try:
        import ctypes
        from ctypes import wintypes

        class SHELLEXECUTEINFOW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("fMask", wintypes.ULONG),
                ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR),
                ("lpFile", wintypes.LPCWSTR),
                ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR),
                ("nShow", ctypes.c_int),
                ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", ctypes.c_void_p),
                ("lpClass", wintypes.LPCWSTR),
                ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD),
                ("hIconOrMonitor", wintypes.HANDLE),
                ("hProcess", wintypes.HANDLE),
            ]

        SEE_MASK_NOCLOSEPROCESS = 0x00000040
        sei = SHELLEXECUTEINFOW()
        sei.cbSize = ctypes.sizeof(SHELLEXECUTEINFOW)
        sei.fMask = SEE_MASK_NOCLOSEPROCESS
        sei.lpVerb = "runas"
        sei.lpFile = "schtasks.exe"
        sei.lpParameters = params
        sei.nShow = 0  # SW_HIDE

        if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(sei)):
            return False
        if sei.hProcess:
            ctypes.windll.kernel32.WaitForSingleObject(sei.hProcess, 15000)
            exit_code = wintypes.DWORD(1)
            ctypes.windll.kernel32.GetExitCodeProcess(sei.hProcess, ctypes.byref(exit_code))
            ctypes.windll.kernel32.CloseHandle(sei.hProcess)
            return exit_code.value == 0
        return True
    except Exception as e:
        print(f"[작업 스케줄러 승격 실행 예외]: {e}")
        return False

def set_auto_start_windows(enable: bool, allow_uac_prompt: bool = True) -> bool:
    """
    Windows 작업 스케줄러(Task Scheduler)에 최고 수준 권한(HighestAvailable)으로 자동 실행 등록/삭제.
    - 부팅/로그온 시 UAC 팝업 없이 자동으로 High Integrity(관리자 권한)로 실행되어
      응답 없음 모달 창(WerFault.exe) 및 작업 관리자 위에서도 UIPI에 막히지 않습니다.
    """
    if sys.platform != "win32":
        return False

    import tempfile
    flags = subprocess.CREATE_NO_WINDOW
    is_admin = config.is_running_as_admin()

    try:
        # 과거 레지스트리 Run 항목은 항상 정리하여 중복 실행 방지
        _cleanup_legacy_registry_run()

        if enable:
            exe_path, args, working_dir = get_auto_start_target()
            xml_content = _build_task_scheduler_xml(exe_path, args, working_dir)
            xml_path = os.path.join(tempfile.gettempdir(), "facetracker_autostart_task.xml")
            with open(xml_path, "w", encoding="utf-16") as f:
                f.write(xml_content)

            try:
                if is_admin:
                    res = subprocess.run(
                        ["schtasks.exe", "/Create", "/TN", TASK_SCHEDULER_NAME, "/XML", xml_path, "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                        timeout=8.0,
                        creationflags=flags
                    )
                    ok = (res.returncode == 0)
                elif allow_uac_prompt:
                    params = f'/Create /TN "{TASK_SCHEDULER_NAME}" /XML "{xml_path}" /F'
                    ok = _run_schtasks_elevated(params)
                else:
                    ok = False
            finally:
                try:
                    if os.path.exists(xml_path):
                        os.remove(xml_path)
                except Exception:
                    pass

            if ok:
                print(f"[FaceTracker] 작업 스케줄러 최고 권한 자동 실행 등록 완료: {exe_path}")
                return True

            # UAC 취소 등으로 작업 스케줄러 등록 실패 시 일반 레지스트리 등록으로 안전 폴백하지 않고 False 반환
            print("[FaceTracker] 작업 스케줄러 최고 권한 자동 실행 등록이 취소되었거나 실패했습니다.")
            return False
        else:
            if not is_task_scheduler_registered():
                print("[FaceTracker] 윈도우 시작 시 자동 실행 해제 완료")
                return True
            if is_admin:
                res = subprocess.run(
                    ["schtasks.exe", "/Delete", "/TN", TASK_SCHEDULER_NAME, "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=8.0,
                    creationflags=flags
                )
                ok = (res.returncode == 0)
            elif allow_uac_prompt:
                params = f'/Delete /TN "{TASK_SCHEDULER_NAME}" /F'
                ok = _run_schtasks_elevated(params)
            else:
                ok = False
            if ok:
                print("[FaceTracker] 작업 스케줄러 자동 실행 해제 완료")
            return ok
    except Exception as e:
        print(f"[시작프로그램 작업 스케줄러 오류]: {e}")
        return False

def launch_elevated_instance() -> bool:
    """현재 FaceTracker를 관리자 권한(High Integrity)으로 즉시 새 인스턴스 실행"""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        exe_path, args, working_dir = get_auto_start_target()
        relaunch_args = f"{args} --relaunch".strip()
        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe_path, relaunch_args, working_dir, 1)
        return ret > 32
    except Exception as e:
        print(f"[FaceTracker] 관리자 권한 재실행 오류: {e}")
        return False

def _is_click_bar_mutex_alive() -> bool:
    """FindWindowW 창 순회 없이 커널 Mutex 존재 여부만으로 ClickBar 실행 상태를 0ms 비블로킹 확인"""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        SYNCHRONIZE = 0x00100000
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.OpenMutexW.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        h_mutex = kernel32.OpenMutexW(SYNCHRONIZE, False, CLICKBAR_MUTEX_NAME)
        if h_mutex:
            kernel32.CloseHandle(h_mutex)
            return True
        return False
    except Exception:
        return False

def _signal_click_bar_shutdown() -> bool:
    """FindWindowW 없이 커널 Event 신호를 보내 실행 중인 ClickBar가 안전하게 스스로 종료되도록 요청"""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        EVENT_MODIFY_STATE = 0x0002
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.OpenEventW.restype = wintypes.HANDLE
        kernel32.SetEvent.argtypes = [wintypes.HANDLE]
        kernel32.SetEvent.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        h_ev = kernel32.OpenEventW(EVENT_MODIFY_STATE, False, CLICKBAR_SHUTDOWN_EVENT_NAME)
        if h_ev:
            kernel32.SetEvent(h_ev)
            kernel32.CloseHandle(h_ev)
            return True
        return False
    except Exception:
        return False

class DarkInputDialog(QDialog):
    """글자와 버튼이 선명하고 아름답게 보이는 다크 테마 입력 대화상자"""
    def __init__(self, parent, title, prompt):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setFixedSize(360, 160)
        self.setStyleSheet("""
            QDialog {
                background-color: #182234;
                border: 1px solid #33435C;
                border-radius: 10px;
                font-family: 'Pretendard', 'Malgun Gothic', '맑은 고딕', 'Segoe UI', sans-serif;
            }
            QLabel {
                color: #FFFFFF;
                font-size: 14px;
                font-weight: 700;
            }
            QLineEdit {
                background-color: #0D1420;
                color: #FFFFFF;
                border: 1.5px solid #38BDF8;
                border-radius: 6px;
                padding: 8px 12px;
                font-size: 14px;
                font-weight: 500;
            }
            QLineEdit:focus {
                border: 1.5px solid #7DD3FC;
                background-color: #111A29;
            }
            QPushButton#ConfirmBtn {
                background-color: #0284C7;
                color: #FFFFFF;
                font-size: 13px;
                font-weight: bold;
                border: none;
                border-radius: 6px;
                padding: 9px 18px;
            }
            QPushButton#ConfirmBtn:hover {
                background-color: #0369A1;
            }
            QPushButton#CancelBtn {
                background-color: #334155;
                color: #F8FAFC;
                font-size: 13px;
                font-weight: 600;
                border: none;
                border-radius: 6px;
                padding: 9px 18px;
            }
            QPushButton#CancelBtn:hover {
                background-color: #475569;
            }
        """)
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        
        self.prompt_lbl = QLabel(prompt)
        layout.addWidget(self.prompt_lbl)
        
        self.input_edit = QLineEdit()
        self.input_edit.setMaxLength(25)
        layout.addWidget(self.input_edit)
        
        btn_box = QHBoxLayout()
        btn_box.addStretch()
        
        self.cancel_btn = QPushButton("취소")
        self.cancel_btn.setObjectName("CancelBtn")
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.clicked.connect(self.reject)
        
        self.confirm_btn = QPushButton("확인")
        self.confirm_btn.setObjectName("ConfirmBtn")
        self.confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.confirm_btn.clicked.connect(self.accept)
        
        btn_box.addWidget(self.cancel_btn)
        btn_box.addWidget(self.confirm_btn)
        layout.addLayout(btn_box)
        
        self.input_edit.setFocus()

    def get_text(self):
        return self.input_edit.text()

# ========================================================
# QSS 프리미엄 다크 테마 스타일시트
# ========================================================
STYLE_SHEET = """
QWidget {
    font-family: 'Pretendard', 'Malgun Gothic', '맑은 고딕', 'Segoe UI', -apple-system, sans-serif;
    color: #F8FAFC;
    font-size: 13px;
}

/* 툴팁 스타일 (다크 네이비 고대비 + 스카이블루 테두리) */
QToolTip {
    background-color: #0F172A;
    color: #F8FAFC;
    border: 1.5px solid #38BDF8;
    border-radius: 6px;
    padding: 7px 11px;
    font-size: 12px;
    font-weight: 500;
}

/* 메인 윈도우 배경 및 테두리 (깊고 정돈된 딥 네이비 블랙) */
#MainContainer {
    background-color: #0A0F1A;
    border: 1.5px solid #2B3B56;
    border-radius: 12px;
}

/* 좌측 사이드바 (메인 배경과 확실한 경계 구분) */
#Sidebar {
    background-color: #0E1524;
    border-right: 1.5px solid #24324A;
    border-top-left-radius: 12px;
    border-bottom-left-radius: 12px;
}

/* 사이드바 탭 버튼 (선명하고 큼직한 가독성) */
QPushButton.NavButton {
    background-color: transparent;
    color: #CBD5E1;
    text-align: left;
    font-size: 14px;
    font-weight: 600;
    padding: 13px 18px;
    border: none;
    border-radius: 8px;
}

QPushButton.NavButton:hover {
    background-color: #1A263A;
    color: #FFFFFF;
}

QPushButton.NavButton:checked {
    background-color: #1E293B;
    color: #38BDF8;
    border-left: 4px solid #10B981;
    font-weight: bold;
}

/* 글래스모피즘 대시보드 카드 (메인 배경에서 확연히 떠오르는 고대비 밝은 톤) */
QFrame.DashboardCard {
    background-color: #182234;
    border: 1.5px solid #2D3E5B;
    border-radius: 10px;
}

QFrame.DashboardCard:hover {
    border-color: #3B4F73;
}

/* 대형 시작 버튼 (기본: 에메랄드 네온 글로우) */
QPushButton#StartButton {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #10B981, stop:1 #059669);
    color: #FFFFFF;
    font-size: 16px;
    font-weight: 800;
    border-radius: 25px;
    border: 1.5px solid #34D399;
    padding: 14px 28px;
    letter-spacing: 0.5px;
}

QPushButton#StartButton:hover {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #34D399, stop:1 #10B981);
}

QPushButton#StartButton:checked {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #EF4444, stop:1 #DC2626);
    border: 1.5px solid #F87171;
}

QPushButton#StartButton:checked:hover {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #F87171, stop:1 #EF4444);
}

/* 슬라이더 스타일링 (카드 내부 깊은 음각 효과 & 선명한 핸들) */
QSlider::groove:horizontal {
    border: 1px solid #2A3B54;
    height: 7px;
    background: #0D1420;
    border-radius: 3px;
}

QSlider::sub-page:horizontal {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284C7, stop:1 #38BDF8);
    border-radius: 3px;
}

QSlider::handle:horizontal {
    background: #38BDF8;
    border: 2px solid #FFFFFF;
    width: 18px;
    height: 18px;
    margin: -6px 0;
    border-radius: 9px;
}

QSlider::handle:horizontal:hover {
    background: #7DD3FC;
    width: 20px;
    height: 20px;
    margin: -7px 0;
    border-radius: 10px;
}

/* 콤보박스 (카드 대비 뚜렷한 음각 디자인과 고대비 텍스트) */
QComboBox {
    background-color: #0D1420;
    border: 1.5px solid #2D3E5B;
    border-radius: 6px;
    padding: 6px 12px;
    color: #FFFFFF;
    font-size: 13px;
    font-weight: 500;
}

QComboBox:hover {
    border-color: #38BDF8;
}

QComboBox::drop-down {
    border: none;
    width: 24px;
}

QComboBox QAbstractItemView {
    background-color: #182234;
    border: 1.5px solid #38BDF8;
    color: #FFFFFF;
    font-size: 13px;
    selection-background-color: #0284C7;
    selection-color: #FFFFFF;
    padding: 4px;
}

/* 체크박스 (또렷한 글씨와 선명한 체크 박스) */
QCheckBox {
    color: #F1F5F9;
    font-size: 13px;
    font-weight: 500;
    spacing: 9px;
}

QCheckBox::indicator {
    width: 18px;
    height: 18px;
    border-radius: 4px;
    border: 1.5px solid #3D5174;
    background-color: #0D1420;
}

QCheckBox::indicator:hover {
    border-color: #38BDF8;
}

QCheckBox::indicator:checked {
    background-color: #10B981;
    border-color: #34D399;
}

/* 보조 버튼 */
QPushButton.SecondaryButton {
    background-color: #243247;
    color: #F8FAFC;
    font-size: 12px;
    font-weight: 600;
    border: 1px solid #3D5174;
    border-radius: 6px;
    padding: 7px 14px;
}

QPushButton.SecondaryButton:hover {
    background-color: #33435C;
    color: #FFFFFF;
    border-color: #38BDF8;
}

/* 강조 보조 버튼 */
QPushButton.PrimaryActionBtn {
    background-color: #0284C7;
    color: #FFFFFF;
    font-size: 12px;
    font-weight: bold;
    border: 1px solid #38BDF8;
    border-radius: 6px;
    padding: 7px 14px;
}

QPushButton.PrimaryActionBtn:hover {
    background-color: #0369A1;
}

/* 위험/삭제 버튼 */
QPushButton.DangerBtn {
    background-color: #4A1A1A;
    color: #FCA5A5;
    font-size: 12px;
    font-weight: bold;
    border: 1px solid #991B1B;
    border-radius: 6px;
    padding: 7px 14px;
}

QPushButton.DangerBtn:hover {
    background-color: #5C1D1D;
    color: #EF4444;
    border-color: #DC2626;
}

/* 스크롤 영역 */
QScrollArea {
    border: none;
    background: transparent;
}
"""

class CustomTitleBar(QWidget):
    """모던 다크 커스텀 타이틀바 (창 드래그 및 최소화/닫기 버튼 내장)"""
    def __init__(self, parent):
        super().__init__(parent)
        self.win = parent
        self.drag_position = QPoint()
        self.setFixedHeight(38)
        
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 10, 0)
        
        # 타이틀바 텍스트
        self.title_lbl = QLabel("Face Tracker")
        self.title_lbl.setStyleSheet("color: #E2E8F0; font-size: 13px; font-weight: 700; letter-spacing: 0.3px;")
        layout.addWidget(self.title_lbl)
        
        version_lbl = QLabel("v1.0")
        version_lbl.setStyleSheet("color: #64748B; font-size: 11px; font-weight: bold; margin-left: 6px;")
        layout.addWidget(version_lbl)
        
        layout.addStretch()
        
        # 최소화 버튼
        self.min_btn = QPushButton("─")
        self.min_btn.setFixedSize(28, 28)
        self.min_btn.setStyleSheet("""
            QPushButton { background: transparent; color: #CBD5E1; border: none; font-size: 11px; border-radius: 4px; }
            QPushButton:hover { background: #1E293B; color: #FFFFFF; }
        """)
        self.min_btn.clicked.connect(self.win.showMinimized)
        layout.addWidget(self.min_btn)
        
        # 닫기 버튼
        self.close_btn = QPushButton("✕")
        self.close_btn.setFixedSize(28, 28)
        self.close_btn.setStyleSheet("""
            QPushButton { background: transparent; color: #CBD5E1; border: none; font-size: 13px; border-radius: 4px; }
            QPushButton:hover { background: #DC2626; color: #FFFFFF; }
        """)
        self.close_btn.clicked.connect(self.win.close)
        layout.addWidget(self.close_btn)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_position = event.globalPosition().toPoint() - self.win.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.MouseButton.LeftButton and not self.drag_position.isNull():
            self.win.move(event.globalPosition().toPoint() - self.drag_position)
            event.accept()


class ClickableValueBadge(QWidget):
    """
    설정 화면에서 숫자를 클릭했을 때 인라인으로 직접 입력 및 수정할 수 있는 상호작용형 뱃지 위젯.
    - 평소에는 포인팅 핸드 커서와 호버 테두리가 있는 깔끔한 숫자 라벨로 표시됩니다.
    - 클릭 시 즉시 입력창(QLineEdit)으로 전환되어 키보드로 숫자를 직접 타이핑할 수 있습니다.
    - Enter를 누르거나 포커스를 벗어나면 유효 범위(min_val~max_val)로 자동 클램핑되어
      연결된 슬라이더 및 config 설정에 즉각 반영됩니다.
    - Esc 키를 누르면 변경을 취소하고 원래 값으로 돌아옵니다.
    """
    def __init__(self, initial_text, min_val, max_val, is_float=False, scale=1.0, suffix="", color="#38BDF8", tooltip=None, slider=None, parent=None):
        super().__init__(parent)
        self.min_val = min_val
        self.max_val = max_val
        self.is_float = is_float
        self.scale = scale
        self.suffix = suffix
        self.color = color
        self.slider = slider
        self._is_editing = False
        
        # 고정 폭 54px 및 높이 28px로 컴팩트하게 설정하여 그리드 정렬을 칼같이 일치시킴
        self.setFixedSize(54, 28)
        
        self.stack_layout = QStackedLayout(self)
        self.stack_layout.setContentsMargins(0, 0, 0, 0)
        
        # 1. 보기 모드 (QLabel)
        self.label = QLabel(initial_text)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setCursor(Qt.CursorShape.PointingHandCursor)
        self._apply_label_style()
        if tooltip:
            self.label.setToolTip(f"{tooltip}\n💡 숫자를 클릭하면 키보드로 직접 입력할 수 있습니다.")
        else:
            self.label.setToolTip("💡 숫자를 클릭하면 키보드로 직접 입력할 수 있습니다.")
        self.label.mousePressEvent = self._on_label_clicked
        self.stack_layout.addWidget(self.label)
        
        # 2. 편집 모드 (QLineEdit)
        self.edit = QLineEdit()
        self.edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.edit.setStyleSheet(f"""
            QLineEdit {{
                background-color: #0F172A;
                color: {self.color};
                font-size: 13px;
                font-weight: 800;
                border: 1.5px solid {self.color};
                border-radius: 4px;
                padding: 1px 2px;
            }}
        """)
        self.edit.returnPressed.connect(self._commit_edit)
        self.edit.editingFinished.connect(self._commit_edit)
        self.stack_layout.addWidget(self.edit)
        
        self.stack_layout.setCurrentIndex(0)

    def _apply_label_style(self):
        self.label.setStyleSheet(f"""
            QLabel {{
                color: {self.color};
                font-size: 13px;
                font-weight: 800;
                padding: 1px 2px;
                border-radius: 4px;
                border: 1px solid transparent;
            }}
            QLabel:hover {{
                background-color: #1E293B;
                border: 1px dashed {self.color};
            }}
        """)

    def _on_label_clicked(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._start_edit()

    def _start_edit(self):
        self._is_editing = True
        raw = self.label.text().replace(self.suffix, "").strip()
        self.edit.setText(raw)
        self.stack_layout.setCurrentIndex(1)
        self.edit.setFocus()
        self.edit.selectAll()

    def _commit_edit(self):
        if not self._is_editing:
            return
        self._is_editing = False
        text = self.edit.text().replace(self.suffix, "").strip()
        try:
            if self.is_float:
                val = float(text)
                val = max(float(self.min_val), min(float(self.max_val), val))
                slider_val = int(round(val * self.scale))
            else:
                val = int(round(float(text)))
                val = max(int(self.min_val), min(int(self.max_val), val))
                slider_val = val
            
            if self.slider is not None:
                self.slider.setValue(slider_val)
            else:
                if self.is_float:
                    self.setText(f"{val:.1f}{self.suffix}")
                else:
                    self.setText(f"{val}{self.suffix}")
        except Exception:
            pass
        self.stack_layout.setCurrentIndex(0)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._is_editing = False
            self.stack_layout.setCurrentIndex(0)
            return
        super().keyPressEvent(event)

    def setText(self, text):
        self.label.setText(text)

    def text(self):
        return self.label.text()

    def setToolTip(self, tip):
        self.label.setToolTip(f"{tip}\n💡 숫자를 클릭하면 키보드로 직접 입력할 수 있습니다.")

    def setStyleSheet(self, style):
        self.label.setStyleSheet(style)


class FaceTrackerGUI(QWidget):
    # 백엔드 스레드로부터 비디오 프레임 전달받는 Qt 시그널
    frame_received_signal = Signal(QImage, bool, int, int, int, int, int)
    tracking_toggled_signal = Signal(bool)

    def __init__(self, app_config, tracker, show_event_handle=None):
        super().__init__()
        self.config = app_config
        self.tracker = tracker
        self._show_event_handle = show_event_handle
        
        # 윈도우 기본 설정 (프레임리스 + 둥근 모서리)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(880, 750)
        self.setMinimumSize(820, 700)
        
        self.setStyleSheet(STYLE_SHEET)
        
        self._win_icon_big = None
        self._win_icon_small = None
        self._taskbar_style_applied = False
        self._ico_path = os.path.join(config.get_base_dir(), "facetracker.ico")
        if not os.path.exists(self._ico_path):
            fallback_ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), "facetracker.ico")
            if os.path.exists(fallback_ico):
                self._ico_path = fallback_ico
        if os.path.exists(self._ico_path):
            self.setWindowIcon(QIcon(self._ico_path))
        self.setWindowTitle("Face Tracker")
        
        # 카메라 하드웨어 이름 매핑 리스트: [(id, name), ...]
        self.camera_device_list = self._detect_camera_names()
        
        # 메인 컨테이너
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        
        self.container = QWidget()
        self.container.setObjectName("MainContainer")
        container_layout = QVBoxLayout(self.container)
        container_layout.setContentsMargins(0, 0, 0, 0)
        container_layout.setSpacing(0)
        
        # 1. 커스텀 타이틀바
        self.title_bar = CustomTitleBar(self)
        container_layout.addWidget(self.title_bar)
        
        # 2. 본문 (사이드바 + 스택 위젯 콘텐츠)
        content_box = QHBoxLayout()
        content_box.setContentsMargins(0, 0, 0, 0)
        content_box.setSpacing(0)
        
        # 좌측 사이드바
        self.sidebar = self._build_sidebar()
        content_box.addWidget(self.sidebar)
        
        # 우측 페이지 스택
        self.page_stack = QStackedWidget()
        self.page_stack.setStyleSheet("background-color: transparent;")
        
        self.home_page = self._build_home_page()
        self.settings_page = self._build_settings_page()
        self.help_page = self._build_help_page()
        
        self.page_stack.addWidget(self.home_page)
        self.page_stack.addWidget(self.settings_page)
        self.page_stack.addWidget(self.help_page)
        
        content_box.addWidget(self.page_stack)
        container_layout.addLayout(content_box)
        main_layout.addWidget(self.container)
        
        # 시그널 연결
        self.frame_received_signal.connect(self.update_video_frame)
        self.tracking_toggled_signal.connect(self.sync_tracking_ui)
        
        self.is_recording_hotkey = False
        self._is_frame_busy = False

        # 머무름 클릭 바(Click Bar) 서브프로세스 관리
        self.click_bar_process = None
        self.click_bar_timer = QTimer(self)
        self.click_bar_timer.timeout.connect(self._check_click_bar_status)
        self.click_bar_timer.start(200)

        # 설정에 따라 시작 시 홈 화면 토글을 켜서 클릭바 자동 실행 (다음에 FaceTracker 열었을 때 적용)
        if self.config.get("enable_click_bar", False):
            QTimer.singleShot(400, lambda: self.click_bar_chk.setChecked(True))

        # 설정에 따라 앱 실행 시 추적기 자동 시작 (추적 시작 버튼 누르지 않아도 바로 추적)
        if self.config.get("auto_start_tracking", False):
            def _auto_start_tracking():
                if self.tracker:
                    self.tracker.set_tracking(True)
                    self.sync_tracking_ui(True)
                    print("[FaceTracker] '앱 실행 시 추적기 실행' 설정에 따라 코끝 추적이 자동 시작되었습니다.")
            QTimer.singleShot(600, _auto_start_tracking)

        # 설정에 'auto_start_windows'가 켜져 있고 이미 관리자 권한으로 실행 중인 경우에만
        # 작업 스케줄러 경로를 무팝업으로 자동 최신화 동기화 (일반 권한 실행 시 불필요한 UAC 팝업 방지)
        if self.config.get("auto_start_windows", False) and config.is_running_as_admin():
            set_auto_start_windows(True, allow_uac_prompt=False)

    def _detect_camera_names(self):
        """
        Windows DirectShow COM(ICreateDevEnum / IPropertyBag) API로
        OpenCV cv2.CAP_DSHOW 인덱스와 1:1 정확히 일치하는 실제 카메라 하드웨어 명칭을 5ms 이내에 조회.
        (Nuitka 단독 실행 환경에서도 QtMultimedia 플러그인이나 PowerShell 없이 100% 정확히 작동)
        """
        # 1. 최우선: Windows DirectShow COM 네이티브 열거 (인덱스 & 이름 100% 1:1 일치)
        try:
            from tracker import enumerate_dshow_cameras
            dshow_cams = enumerate_dshow_cameras()
            if dshow_cams:
                print(f"[카메라 감지 완료] DirectShow 검출 목록: {dshow_cams}")
                return dshow_cams
        except Exception as e:
            print(f"[카메라 감지] DirectShow 열거 예외: {e}")

        return [(0, "기본 카메라 (카메라 0)"), (1, "카메라 1")]

    def _get_current_cam_name(self):
        cur_id = self.config.get("camera_id", 0)
        for cid, cname in self.camera_device_list:
            if cid == cur_id:
                return cname
        return f"카메라 {cur_id}"

    def _build_sidebar(self):
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(160)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(12, 16, 12, 16)
        layout.setSpacing(8)
        
        # 네비게이션 버튼들 (Home, Settings, Help 만 깔끔하게 배치)
        self.nav_home = QPushButton("  🏠  Home")
        self.nav_home.setProperty("class", "NavButton")
        self.nav_home.setCheckable(True)
        self.nav_home.setChecked(True)
        self.nav_home.clicked.connect(lambda: self._switch_page(0))
        layout.addWidget(self.nav_home)
        
        self.nav_settings = QPushButton("  ⚙️  Settings")
        self.nav_settings.setProperty("class", "NavButton")
        self.nav_settings.setCheckable(True)
        self.nav_settings.clicked.connect(lambda: self._switch_page(1))
        layout.addWidget(self.nav_settings)
        
        self.nav_help = QPushButton("  ❓  Help")
        self.nav_help.setProperty("class", "NavButton")
        self.nav_help.setCheckable(True)
        self.nav_help.clicked.connect(lambda: self._switch_page(2))
        layout.addWidget(self.nav_help)
        
        layout.addStretch()
        
        # 하단 단축키 힌트
        shortcut_box = QFrame()
        shortcut_box.setStyleSheet("background-color: #131B2A; border: 1px solid #28374E; border-radius: 8px; padding: 8px;")
        sc_layout = QVBoxLayout(shortcut_box)
        sc_layout.setContentsMargins(6, 6, 6, 6)
        sc_lbl = QLabel("Toggle Hotkey")
        sc_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; font-weight: bold; letter-spacing: 0.5px;")
        self.sc_key_lbl = QLabel(f"[{self.config.get('tracking_toggle_key', 'F12').upper()}]")
        self.sc_key_lbl.setStyleSheet("color: #38BDF8; font-size: 13px; font-weight: 800;")
        sc_layout.addWidget(sc_lbl)
        sc_layout.addWidget(self.sc_key_lbl)
        layout.addWidget(shortcut_box)
        
        return sidebar

    def _switch_page(self, index):
        self.page_stack.setCurrentIndex(index)
        self.nav_home.setChecked(index == 0)
        self.nav_settings.setChecked(index == 1)
        self.nav_help.setChecked(index == 2)
        config.trim_process_memory()

    # ========================================================
    # 1. Home Page: 대형 카메라 화면 + 카메라 퀵 제어 + START 버튼
    # ========================================================
    def _build_home_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 14, 20, 16)
        layout.setSpacing(10)
        
        # 1-1. 대형 라이브 카메라 프리뷰 카드 (순수 카메라 화면만 단순하게 표시)
        video_card = QFrame()
        video_card.setProperty("class", "DashboardCard")
        vc_layout = QVBoxLayout(video_card)
        vc_layout.setContentsMargins(14, 14, 14, 14)
        vc_layout.setSpacing(0)
        
        # 비디오 캔버스 라벨 (가로 480px, 세로 330px - 4:3 비율 최적화)
        self.video_canvas = QLabel()
        self.video_canvas.setFixedSize(480, 330)
        self.video_canvas.setStyleSheet("background-color: #000000; border: 1.5px solid #2B3A54; border-radius: 8px;")
        self.video_canvas.setAlignment(Qt.AlignmentFlag.AlignCenter)
        vc_layout.addWidget(self.video_canvas, 0, Qt.AlignmentFlag.AlignCenter)
        
        layout.addWidget(video_card)
        
        # 1-2. 카메라 퀵 컨트롤 카드 (실제 카메라 이름 반영!)
        cam_ctrl_card = QFrame()
        cam_ctrl_card.setProperty("class", "DashboardCard")
        cc_layout = QVBoxLayout(cam_ctrl_card)
        cc_layout.setContentsMargins(14, 8, 14, 8)
        cc_layout.setSpacing(8)
        
        # 1행: 카메라 선택 (실제 하드웨어 명칭 노출) + 실시간 FPS 및 해상도 뱃지 (상단에서 이동)
        row1 = QHBoxLayout()
        row1.setSpacing(10)
        cam_lbl = QLabel("카메라 선택:")
        cam_lbl.setStyleSheet("color: #F1F5F9; font-size: 13px; font-weight: 600;")
        
        self.cam_combo = QComboBox()
        cur_cam_id = self.config.get("camera_id", 0)
        cur_idx = 0
        for idx, (cid, cname) in enumerate(self.camera_device_list):
            self.cam_combo.addItem(cname, cid)
            if cid == cur_cam_id:
                cur_idx = idx
        self.cam_combo.setCurrentIndex(cur_idx)
        self.cam_combo.currentIndexChanged.connect(self._on_camera_changed)
        
        row1.addWidget(cam_lbl)
        row1.addWidget(self.cam_combo, 1)
        
        # 상단 프리뷰에서 아래로 옮겨온 실시간 FPS 및 해상도 뱃지 (가로 148px, 세로 32px로 완전 고정하여 숫자 변동 시 떨림 방지)
        self.cam_fps_lbl = QLabel("FPS: 0 | 640×480")
        self.cam_fps_lbl.setFixedSize(148, 32)
        self.cam_fps_lbl.setStyleSheet("""
            QLabel {
                color: #38BDF8;
                background-color: #0F172A;
                border: 1.5px solid rgba(56, 189, 248, 0.45);
                border-radius: 6px;
                padding: 0px 8px;
                font-size: 12px;
                font-weight: 800;
            }
        """)
        self.cam_fps_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cam_fps_lbl.setToolTip("실시간 프레임레이트(FPS) 및 카메라 해상도")
        row1.addWidget(self.cam_fps_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        cc_layout.addLayout(row1)

        # 2행: UIPI 시스템 권한 보호 상태 표시 및 원클릭 승격 바 (카메라 선택과 고급 설정 버튼 사이 배치)
        uipi_row = QHBoxLayout()
        uipi_row.setSpacing(8)
        if config.is_running_as_admin():
            uipi_lbl = QLabel("🛡️ 시스템 권한 보호 활성 (관리자 권한 · 응답 없음 모달/작업 관리자 위에서도 무중단 동작)")
            uipi_lbl.setStyleSheet(
                "color: #34D399; background-color: #064E3B; border: 1px solid #10B981; "
                "border-radius: 6px; padding: 5px 10px; font-size: 11.5px; font-weight: 700;"
            )
            uipi_row.addWidget(uipi_lbl, 1)
        else:
            uipi_lbl = QLabel("⚠️ 일반 권한 실행 중 (응답 없음 모달/관리자 창에서 OS가 커서를 차단할 수 있음)")
            uipi_lbl.setStyleSheet(
                "color: #FCD34D; background-color: #451A03; border: 1px solid #D97706; "
                "border-radius: 6px; padding: 5px 10px; font-size: 11.5px; font-weight: 700;"
            )
            elevate_btn = QPushButton("🛡️ 관리자 권한으로 재시작")
            elevate_btn.setProperty("class", "PrimaryActionBtn")
            elevate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            elevate_btn.clicked.connect(self._on_relaunch_as_admin)
            uipi_row.addWidget(uipi_lbl, 1)
            uipi_row.addWidget(elevate_btn)
        cc_layout.addLayout(uipi_row)
        
        # 3행: 카메라 고급 설정 창 열기 버튼 (홈 화면을 심플하게 정돈)
        adv_cam_btn = QPushButton("📷  카메라 고급 설정 창 열기 (DirectShow Property Page)")
        adv_cam_btn.setProperty("class", "SecondaryButton")
        adv_cam_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        adv_cam_btn.clicked.connect(self._open_cam_adv_settings)
        cc_layout.addWidget(adv_cam_btn)
        
        layout.addWidget(cam_ctrl_card)
        
        # 1-3. 하단 대형 START / STOP 토글 버튼 영역
        btn_card = QFrame()
        btn_card.setStyleSheet("background-color: transparent;")
        bc_layout = QVBoxLayout(btn_card)
        bc_layout.setContentsMargins(0, 2, 0, 0)
        bc_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        # 보조 기능: 머무름 클릭 바 토글 체크박스
        aux_box = QHBoxLayout()
        aux_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.click_bar_chk = QCheckBox("🖱️  머무름 클릭 바 (Click Bar) 함께 실행")
        self.click_bar_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self.click_bar_chk.setStyleSheet("""
            QCheckBox {
                color: #38BDF8;
                font-size: 13px;
                font-weight: 700;
                padding: 6px 14px;
                background-color: #111A29;
                border: 1.5px solid #233044;
                border-radius: 6px;
            }
            QCheckBox:hover {
                border-color: #38BDF8;
                background-color: #162235;
            }
        """)
        self.click_bar_chk.setChecked(False)
        self.click_bar_chk.toggled.connect(self._on_click_bar_toggled)
        aux_box.addWidget(self.click_bar_chk)
        bc_layout.addLayout(aux_box)
        bc_layout.addSpacing(6)

        cur_hk = str(self.config.get("tracking_toggle_key", "f12")).upper()
        self.start_btn = QPushButton(f"▶   START TRACKING ({cur_hk})")
        self.start_btn.setObjectName("StartButton")
        self.start_btn.setCheckable(True)
        self.start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_btn.setFixedSize(480, 52)
        
        # 에메랄드 글로우 드롭 섀도우 효과
        self.btn_glow = QGraphicsDropShadowEffect(self)
        self.btn_glow.setBlurRadius(24)
        self.btn_glow.setColor(QColor(16, 185, 129, 140))
        self.btn_glow.setOffset(0, 2)
        self.start_btn.setGraphicsEffect(self.btn_glow)
        
        self.start_btn.clicked.connect(self._toggle_tracking_clicked)
        bc_layout.addWidget(self.start_btn)
        
        # 하단 상태 텍스트
        self.status_text = QLabel(f"상태: 비활성 ({cur_hk}를 누르거나 위 버튼을 클릭하여 추적 시작)")
        self.status_text.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600; margin-top: 6px;")
        self.status_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bc_layout.addWidget(self.status_text)
        
        layout.addWidget(btn_card)
        return page

    # ========================================================
    # 2. Settings Page: 모션 감도 슬라이더 + 단축키 + 프로필 관리
    # ========================================================
    def _build_settings_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 16, 24, 16)
        layout.setSpacing(12)
        
        # 상단 타이틀 & 초기화 버튼
        title_box = QHBoxLayout()
        st_lbl = QLabel("⚙️ Tracking & Motion Settings")
        st_lbl.setStyleSheet("font-size: 17px; font-weight: 800; color: #FFFFFF;")
        
        reset_btn = QPushButton("↺  기본값 복원")
        reset_btn.setProperty("class", "SecondaryButton")
        reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        reset_btn.clicked.connect(self._on_reset_defaults)
        
        title_box.addWidget(st_lbl)
        title_box.addStretch()
        title_box.addWidget(reset_btn)
        layout.addLayout(title_box)
        
        # 스크롤 영역
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        
        content = QWidget()
        c_layout = QVBoxLayout(content)
        c_layout.setContentsMargins(0, 0, 8, 0)
        c_layout.setSpacing(14)
        c_layout.setAlignment(Qt.AlignmentFlag.AlignTop)  # 위에서부터 자연스럽게 정렬 (아래 여백 허용)
        
        # 2-1. 시작 및 시스템 자동 실행 설정 카드 (최상단 배치!)
        startup_card = QFrame()
        startup_card.setProperty("class", "DashboardCard")
        startup_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        sc_layout = QVBoxLayout(startup_card)
        sc_layout.setContentsMargins(18, 16, 18, 16)
        sc_layout.setSpacing(14)

        sc_title = QLabel("시작 및 자동 실행 설정")
        sc_title.setStyleSheet("font-size: 14px; font-weight: 800; color: #38BDF8; letter-spacing: 0.5px;")
        sc_layout.addWidget(sc_title)

        chk_grid = QGridLayout()
        chk_grid.setHorizontalSpacing(24)
        chk_grid.setVerticalSpacing(12)

        chk_style = """
            QCheckBox {
                color: #F1F5F9;
                font-size: 13px;
                font-weight: 700;
                spacing: 8px;
            }
            QCheckBox:hover {
                color: #38BDF8;
            }
        """

        # 1) 윈도우 시작 시 실행하기 (작업 스케줄러 최고 권한 자동 등록 - 부팅 시 UAC 팝업 없음)
        self.auto_start_win_chk = QCheckBox("윈도우 시작 시 실행하기 (최고 권한 자동 실행)")
        self.auto_start_win_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self.auto_start_win_chk.setStyleSheet(chk_style)
        self.auto_start_win_chk.setToolTip(
            "Windows 작업 스케줄러에 최고 수준 권한으로 등록하여,\n"
            "부팅 시 UAC 팝업 없이 자동으로 응답 없음 모달/작업 관리자 위에서도 무중단 동작합니다."
        )
        reg_active = is_auto_start_windows_registered()
        cfg_active = self.config.get("auto_start_windows", False)
        self.auto_start_win_chk.setChecked(reg_active or cfg_active)
        self.auto_start_win_chk.toggled.connect(self._on_auto_start_win_toggled)
        chk_grid.addWidget(self.auto_start_win_chk, 0, 0)

        # 2) 앱 실행 시 클릭바 실행 (아이콘 제거, 순수 텍스트)
        self.settings_click_bar_chk = QCheckBox("앱 실행 시 클릭바 실행")
        self.settings_click_bar_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_click_bar_chk.setStyleSheet(chk_style)
        self.settings_click_bar_chk.setChecked(self.config.get("enable_click_bar", False))
        self.settings_click_bar_chk.toggled.connect(self._on_settings_click_bar_toggled)
        chk_grid.addWidget(self.settings_click_bar_chk, 0, 1)

        # 3) 앱 실행 시 추적기 실행 (오른쪽 가로 나란히 배치)
        self.auto_start_tracking_chk = QCheckBox("앱 실행 시 추적기 실행")
        self.auto_start_tracking_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self.auto_start_tracking_chk.setStyleSheet(chk_style)
        self.auto_start_tracking_chk.setChecked(self.config.get("auto_start_tracking", False))
        self.auto_start_tracking_chk.toggled.connect(self._on_auto_start_tracking_toggled)
        chk_grid.addWidget(self.auto_start_tracking_chk, 1, 0)

        # 4) 페이스 트래커 닫을 때 클릭바도 같이 닫기
        self.close_clickbar_on_exit_chk = QCheckBox("페이스 트래커 닫을 때 클릭바도 같이 닫기")
        self.close_clickbar_on_exit_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_clickbar_on_exit_chk.setStyleSheet(chk_style)
        self.close_clickbar_on_exit_chk.setChecked(self.config.get("close_clickbar_on_exit", True))
        self.close_clickbar_on_exit_chk.toggled.connect(self._on_close_clickbar_on_exit_toggled)
        chk_grid.addWidget(self.close_clickbar_on_exit_chk, 1, 1)

        # 5) 앱 실행 시 최소화 상태로 시작
        self.start_minimized_chk = QCheckBox("앱 실행 시 창 최소화 상태로 시작")
        self.start_minimized_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_minimized_chk.setStyleSheet(chk_style)
        self.start_minimized_chk.setToolTip(
            "부팅 자동 실행 시 메인 설정 창이 화면을 가리지 않고\n"
            "작업 표시줄에 최소화된 상태로 조용히 시작합니다."
        )
        self.start_minimized_chk.setChecked(self.config.get("start_minimized", False))
        self.start_minimized_chk.toggled.connect(self._on_start_minimized_toggled)
        chk_grid.addWidget(self.start_minimized_chk, 2, 0)

        sc_layout.addLayout(chk_grid)

        c_layout.addWidget(startup_card)

        # 2-2. 모션 및 감도 컨트롤 카드
        motion_card = QFrame()
        motion_card.setProperty("class", "DashboardCard")
        motion_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        mc_layout = QVBoxLayout(motion_card)
        mc_layout.setContentsMargins(18, 16, 18, 16)
        mc_layout.setSpacing(14)
        
        mc_title = QLabel("모션 및 감도 컨트롤")
        mc_title.setStyleSheet("font-size: 14px; font-weight: 800; color: #38BDF8; letter-spacing: 0.5px;")
        mc_layout.addWidget(mc_title)
        
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(0, 0)  # 좌측 라벨
        grid.setColumnStretch(1, 0)  # 좌측 숫자 뱃지 (54px 고정)
        grid.setColumnStretch(2, 1)  # 좌측 슬라이더 (남은 가로 공간 최대 확장)
        grid.setColumnStretch(3, 0)  # 우측 라벨
        grid.setColumnStretch(4, 0)  # 우측 숫자 뱃지 (54px 고정)
        grid.setColumnStretch(5, 1)  # 우측 슬라이더 (남은 가로 공간 최대 확장)
        
        def make_field_lbl(text, tooltip=None):
            lbl = QLabel(text)
            lbl.setFixedWidth(70)
            lbl.setStyleSheet("color: #F1F5F9; font-size: 13px; font-weight: 600;")
            if tooltip:
                lbl.setToolTip(tooltip)
                lbl.setCursor(Qt.CursorShape.PointingHandCursor)
            return lbl

        tip_sx = "가로(좌/우) 머리 움직임에 대한 마우스 포인터 이동 속도와 민감도를 조절합니다.\n값이 클수록 적은 움직임으로도 커서가 더 멀리 이동합니다."
        tip_sy = "세로(상/하) 머리 움직임에 대한 마우스 포인터 이동 속도와 민감도를 조절합니다.\n값이 클수록 적은 고개 움직임으로도 화면 위아래를 빠르게 이동합니다."
        tip_th = "미세한 머리 떨림이나 호흡으로 인한 불필요한 커서 흔들림을 방지하는 최소 움직임 임계값(Deadzone)입니다.\n이 값 이하의 미세한 움직임은 무시하여 정지 상태를 안정적으로 유지합니다."
        tip_sm = "마우스 포인터의 이동 궤적을 부드럽게 다듬는 평활화 강도입니다.\n값이 클수록 커서 떨림이 줄어들고 움직임이 부드러워지며, 값이 작을수록 즉각적이고 민첩하게 반응합니다."
        tip_acc = "머리를 빠르게 움직일 때 마우스 포인터 이동 거리를 추가 증폭하는 가속 기능입니다.\n고개를 크게 돌리지 않아도 화면 구석까지 손쉽게 이동할 수 있습니다."
        tip_ci = "장시간 사용 시 얼굴 인식 위치의 미세 누적 오차(Drift)를 코끝에 재정렬하는 보정 주기(프레임 단위)입니다.\n기본값 5프레임(30FPS 기준 약 0.16초)이 가장 안정적입니다."
        tip_il = "주변 조명 변화, 모니터 화면 빛 반사, 그림자 등으로 인한 급격한 프레임 밝기 왜곡을 감지하여\n오작동을 방지하는 광량 임계값입니다."
        tip_sp = "재채기나 카메라 순간 노이즈 등으로 인해 마우스 포인터가 갑자기 엉뚱한 위치로\n순간 이동(튐 현상)하는 것을 감지하여 차단하는 최대 이동 제한 픽셀입니다."

        # 민감도 X
        grid.addWidget(make_field_lbl("민감도 X:", tip_sx), 0, 0)
        self.sx_slider = QSlider(Qt.Orientation.Horizontal)
        self.sx_slider.setRange(0, 50)
        self.sx_slider.setValue(int(self.config.get("sensitivity_x", 25)))
        self.sx_slider.setToolTip(tip_sx)
        self.sx_slider.valueChanged.connect(self._on_sx_changed)
        
        self.sx_badge = ClickableValueBadge(
            initial_text=f"{self.config.get('sensitivity_x', 25)}",
            min_val=0, max_val=50, is_float=False, scale=1.0,
            color="#38BDF8", tooltip=tip_sx, slider=self.sx_slider
        )
        grid.addWidget(self.sx_badge, 0, 1)
        grid.addWidget(self.sx_slider, 0, 2)
        
        # 민감도 Y
        grid.addWidget(make_field_lbl("민감도 Y:", tip_sy), 0, 3)
        self.sy_slider = QSlider(Qt.Orientation.Horizontal)
        self.sy_slider.setRange(0, 50)
        self.sy_slider.setValue(int(self.config.get("sensitivity_y", 25)))
        self.sy_slider.setToolTip(tip_sy)
        self.sy_slider.valueChanged.connect(self._on_sy_changed)
        
        self.sy_badge = ClickableValueBadge(
            initial_text=f"{self.config.get('sensitivity_y', 25)}",
            min_val=0, max_val=50, is_float=False, scale=1.0,
            color="#38BDF8", tooltip=tip_sy, slider=self.sy_slider
        )
        grid.addWidget(self.sy_badge, 0, 4)
        grid.addWidget(self.sy_slider, 0, 5)
        
        # 임계값 (Deadzone)
        grid.addWidget(make_field_lbl("임계값:", tip_th), 1, 0)
        self.th_slider = QSlider(Qt.Orientation.Horizontal)
        self.th_slider.setRange(0, 4)
        self.th_slider.setValue(int(self.config.get("motion_threshold", 2)))
        self.th_slider.setToolTip(tip_th)
        self.th_slider.valueChanged.connect(self._on_th_changed)
        
        self.th_badge = ClickableValueBadge(
            initial_text=f"{self.config.get('motion_threshold', 2)}",
            min_val=0, max_val=4, is_float=False, scale=1.0,
            color="#F1F5F9", tooltip=tip_th, slider=self.th_slider
        )
        grid.addWidget(self.th_badge, 1, 1)
        grid.addWidget(self.th_slider, 1, 2)
        
        # 스무딩
        grid.addWidget(make_field_lbl("스무딩:", tip_sm), 1, 3)
        self.sm_slider = QSlider(Qt.Orientation.Horizontal)
        self.sm_slider.setRange(0, 6)
        self.sm_slider.setValue(int(self.config.get("smoothing", 3)))
        self.sm_slider.setToolTip(tip_sm)
        self.sm_slider.valueChanged.connect(self._on_sm_changed)
        
        self.sm_badge = ClickableValueBadge(
            initial_text=f"{self.config.get('smoothing', 3)}",
            min_val=0, max_val=6, is_float=False, scale=1.0,
            color="#34D399", tooltip=tip_sm, slider=self.sm_slider
        )
        grid.addWidget(self.sm_badge, 1, 4)
        grid.addWidget(self.sm_slider, 1, 5)
        
        # 가속도 (좌측: 0, 1, 2열)
        grid.addWidget(make_field_lbl("가속도:", tip_acc), 2, 0)
        self.acc_slider = QSlider(Qt.Orientation.Horizontal)
        self.acc_slider.setRange(0, 10)
        self.acc_slider.setValue(int(self.config.get("acceleration", 5)))
        self.acc_slider.setToolTip(tip_acc)
        self.acc_slider.valueChanged.connect(self._on_accel_changed)
        
        self.acc_badge = ClickableValueBadge(
            initial_text=f"{self.config.get('acceleration', 5)}",
            min_val=0, max_val=10, is_float=False, scale=1.0,
            color="#FBBF24", tooltip=tip_acc, slider=self.acc_slider
        )
        grid.addWidget(self.acc_badge, 2, 1)
        grid.addWidget(self.acc_slider, 2, 2)
        
        # 보정 주기 (우측: 3, 4, 5열)
        grid.addWidget(make_field_lbl("보정 주기:", tip_ci), 2, 3)
        self.ci_slider = QSlider(Qt.Orientation.Horizontal)
        self.ci_slider.setRange(1, 20)
        self.ci_slider.setValue(int(self.config.get("correction_interval", 5)))
        self.ci_slider.setToolTip(tip_ci)
        self.ci_slider.valueChanged.connect(self._on_ci_changed)
        
        self.ci_badge = ClickableValueBadge(
            initial_text=f"{self.config.get('correction_interval', 5)}",
            min_val=1, max_val=20, is_float=False, scale=1.0,
            color="#A78BFA", tooltip=tip_ci, slider=self.ci_slider
        )
        grid.addWidget(self.ci_badge, 2, 4)
        grid.addWidget(self.ci_slider, 2, 5)
        
        # 광량 감지 & 튐 억제
        grid.addWidget(make_field_lbl("광량 감지:", tip_il), 3, 0)
        self.il_slider = QSlider(Qt.Orientation.Horizontal)
        self.il_slider.setRange(10, 300)
        self.il_slider.setValue(int(float(self.config.get("illumination_threshold", 10.0)) * 10))
        self.il_slider.setToolTip(tip_il)
        self.il_slider.valueChanged.connect(self._on_il_changed)
        
        self.il_badge = ClickableValueBadge(
            initial_text=f"{float(self.config.get('illumination_threshold', 10.0)):.1f}",
            min_val=1.0, max_val=30.0, is_float=True, scale=10.0,
            color="#F1F5F9", tooltip=tip_il, slider=self.il_slider
        )
        grid.addWidget(self.il_badge, 3, 1)
        grid.addWidget(self.il_slider, 3, 2)
        
        grid.addWidget(make_field_lbl("튐 억제:", tip_sp), 3, 3)
        self.sp_slider = QSlider(Qt.Orientation.Horizontal)
        self.sp_slider.setRange(50, 500)
        self.sp_slider.setValue(int(float(self.config.get("spike_threshold", 15.0)) * 10))
        self.sp_slider.setToolTip(tip_sp)
        self.sp_slider.valueChanged.connect(self._on_sp_changed)
        
        self.sp_badge = ClickableValueBadge(
            initial_text=f"{float(self.config.get('spike_threshold', 15.0)):.1f}px",
            min_val=5.0, max_val=50.0, is_float=True, scale=10.0, suffix="px",
            color="#F1F5F9", tooltip=tip_sp, slider=self.sp_slider
        )
        grid.addWidget(self.sp_badge, 3, 4)
        grid.addWidget(self.sp_slider, 3, 5)
        
        mc_layout.addLayout(grid)
        c_layout.addWidget(motion_card)
        
        # 2-3. 단축키 설정 카드
        hk_card = QFrame()
        hk_card.setProperty("class", "DashboardCard")
        hk_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        hc_layout = QVBoxLayout(hk_card)
        hc_layout.setContentsMargins(18, 14, 18, 14)
        hc_layout.setSpacing(10)
        
        hc_title = QLabel("단축키 설정")
        hc_title.setStyleSheet("font-size: 14px; font-weight: 800; color: #38BDF8; letter-spacing: 0.5px;")
        hc_layout.addWidget(hc_title)
        
        hk_row = QHBoxLayout()
        self.hk_info_lbl = QLabel(f"단축키: {self.config.get('tracking_toggle_key', 'F12').upper()}")
        self.hk_info_lbl.setStyleSheet("color: #FFFFFF; font-weight: 700; font-size: 13px;")
        
        self.hotkey_btn = QPushButton("단축키 변경")
        self.hotkey_btn.setProperty("class", "SecondaryButton")
        self.hotkey_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hotkey_btn.clicked.connect(self._start_hotkey_recording)
        
        hk_row.addWidget(self.hk_info_lbl)
        hk_row.addStretch()
        hk_row.addWidget(self.hotkey_btn)
        hc_layout.addLayout(hk_row)
        c_layout.addWidget(hk_card)
        
        # 2-4. 프로필 저장 및 관리 카드
        prof_card = QFrame()
        prof_card.setProperty("class", "DashboardCard")
        prof_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        pc_layout = QVBoxLayout(prof_card)
        pc_layout.setContentsMargins(18, 16, 18, 16)
        pc_layout.setSpacing(12)
        
        pc_title = QLabel("💾 설정 프로필 관리 (Profiles)")
        pc_title.setStyleSheet("font-size: 14px; font-weight: 800; color: #38BDF8; letter-spacing: 0.5px;")
        pc_layout.addWidget(pc_title)
        
        # 1행: 프로필 선택 콤보박스
        p_row1 = QHBoxLayout()
        p_lbl = QLabel("현재 프로필:")
        p_lbl.setStyleSheet("color: #F1F5F9; font-size: 13px; font-weight: 600;")
        
        self.profile_combo = QComboBox()
        self._refresh_profile_combo()
        self.profile_combo.currentTextChanged.connect(self._on_profile_selected)
        
        p_row1.addWidget(p_lbl)
        p_row1.addWidget(self.profile_combo, 1)
        pc_layout.addLayout(p_row1)
        
        # 2행: 프로필 조작 버튼들 (새 프로필 추가, 현재 프로필 덮어쓰기, 삭제)
        p_row2 = QHBoxLayout()
        
        save_new_btn = QPushButton("➕ 새 프로필 저장")
        save_new_btn.setProperty("class", "PrimaryActionBtn")
        save_new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_new_btn.clicked.connect(self._on_save_new_profile)
        
        overwrite_btn = QPushButton("💾 현재 프로필 덮어쓰기")
        overwrite_btn.setProperty("class", "SecondaryButton")
        overwrite_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        overwrite_btn.clicked.connect(self._on_overwrite_profile)
        
        delete_btn = QPushButton("🗑️ 삭제")
        delete_btn.setProperty("class", "DangerBtn")
        delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        delete_btn.clicked.connect(self._on_delete_profile)
        
        p_row2.addWidget(save_new_btn)
        p_row2.addWidget(overwrite_btn)
        p_row2.addWidget(delete_btn)
        pc_layout.addLayout(p_row2)
        
        c_layout.addWidget(prof_card)
        c_layout.addStretch()  # 아래 여백을 자연스럽게 남김!
        
        scroll.setWidget(content)
        layout.addWidget(scroll)
        return page

    # ========================================================
    # 3. Help Page
    # ========================================================
    def _build_help_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)
        
        title = QLabel("Face Tracker 사용 안내")
        title.setStyleSheet("font-size: 17px; font-weight: 800; color: #FFFFFF;")
        layout.addWidget(title)
        
        card = QFrame()
        card.setProperty("class", "DashboardCard")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(20, 18, 20, 18)
        c_layout.setSpacing(12)
        
        cur_hk = str(self.config.get("tracking_toggle_key", "f12")).upper()
        tips = [
            f"🎯 <b>마우스 추적 시작/일시정지</b>: Home 탭의 <code>START TRACKING</code> 버튼을 클릭하거나 설정한 단축키(현재 <code>{cur_hk}</code>)를 누르세요.",
            "📷 <b>카메라 제어</b>: Home 탭에서 연결된 웹캠을 선택하고, <code>카메라 고급 설정 창 열기</code>로 노출·밝기 등 드라이버 옵션을 바로 조절할 수 있습니다.",
            "🖱️ <b>머무름 클릭 바 (Click Bar)</b>: Home 탭에서 클릭바를 켜거나 Settings 탭에서 자동 실행·최소화 시작 옵션을 조합해 손을 쓰지 않고 클릭할 수 있습니다.",
            "💾 <b>프로필 관리</b>: Settings 탭에서 '작업용', '정밀조준' 등 사용자별 모션·감도 설정값을 프로필로 저장하고 언제든 전환할 수 있습니다."
        ]
        
        for t in tips:
            lbl = QLabel(t)
            lbl.setStyleSheet("color: #F1F5F9; font-size: 14px; line-height: 1.6; padding: 4px 0;")
            lbl.setWordWrap(True)
            c_layout.addWidget(lbl)
            
        layout.addWidget(card)
        layout.addStretch()
        return page

    # ========================================================
    # 프로필 관리 로직
    # ========================================================
    def _refresh_profile_combo(self):
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        profiles = self.config.get("profiles", {})
        cur = self.config.get("current_profile", "기본")
        for pname in profiles.keys():
            self.profile_combo.addItem(pname)
        self.profile_combo.setCurrentText(cur)
        self.profile_combo.blockSignals(False)

    def _apply_motion_sliders_silently(self, data):
        """슬라이더 시그널 연쇄 저장 없이 모션 설정값 전체(보정 주기 포함)를 UI에 1회 일괄 반영"""
        sx = int(data.get("sensitivity_x", 25))
        sy = int(data.get("sensitivity_y", 25))
        th = int(data.get("motion_threshold", 2))
        sm = int(data.get("smoothing", 3))
        acc = int(data.get("acceleration", 5))
        ci = int(data.get("correction_interval", 5))
        il = float(data.get("illumination_threshold", 10.0))
        sp = float(data.get("spike_threshold", 15.0))

        pairs = [
            (self.sx_slider, sx, self.sx_badge, str(sx)),
            (self.sy_slider, sy, self.sy_badge, str(sy)),
            (self.th_slider, th, self.th_badge, str(th)),
            (self.sm_slider, sm, self.sm_badge, str(sm)),
            (self.acc_slider, acc, self.acc_badge, str(acc)),
            (self.ci_slider, ci, self.ci_badge, str(ci)),
            (self.il_slider, int(round(il * 10)), self.il_badge, f"{il:.1f}"),
            (self.sp_slider, int(round(sp * 10)), self.sp_badge, f"{sp:.1f}px"),
        ]
        for slider, val, badge, text in pairs:
            slider.blockSignals(True)
            slider.setValue(val)
            slider.blockSignals(False)
            badge.setText(text)

    def _on_profile_selected(self, pname):
        if not pname:
            return
        profiles = self.config.get("profiles", {})
        if pname in profiles:
            p_data = profiles[pname]
            self.config["current_profile"] = pname
            
            # 현재 슬라이더 및 config에 프로필 데이터 적용 (1회만 저장)
            for k, v in p_data.items():
                self.config[k] = v
            config.save_config(self.config)
            
            self._apply_motion_sliders_silently(p_data)
            
            if hasattr(self.tracker, "yunet_filter"):
                self.tracker.yunet_filter.config = self.config
                self.tracker.yunet_filter.reset()
                self.tracker.yunet_filter._build_accel_array()
                
            print(f"[프로필] '{pname}' 프로필이 적용되었습니다.")

    def _show_dark_info(self, title, text):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setStyleSheet("""
            QMessageBox { background-color: #182234; border: 1.5px solid #2D3E5B; border-radius: 10px; font-family: 'Pretendard', 'Malgun Gothic', '맑은 고딕', 'Segoe UI', sans-serif; }
            QLabel { color: #FFFFFF; font-size: 14px; font-weight: 600; }
            QPushButton { background-color: #0284C7; color: #FFFFFF; font-size: 13px; font-weight: bold; border-radius: 6px; padding: 7px 20px; min-width: 68px; }
            QPushButton:hover { background-color: #0369A1; }
        """)
        box.exec()

    def _show_dark_warning(self, title, text):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setStyleSheet("""
            QMessageBox { background-color: #182234; border: 1.5px solid #2D3E5B; border-radius: 10px; font-family: 'Pretendard', 'Malgun Gothic', '맑은 고딕', 'Segoe UI', sans-serif; }
            QLabel { color: #FFFFFF; font-size: 14px; font-weight: 600; }
            QPushButton { background-color: #D97706; color: #FFFFFF; font-size: 13px; font-weight: bold; border-radius: 6px; padding: 7px 20px; min-width: 68px; }
            QPushButton:hover { background-color: #B45309; }
        """)
        box.exec()

    def _show_dark_confirm(self, title, text):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setIcon(QMessageBox.Icon.Question)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        yes_btn = box.button(QMessageBox.StandardButton.Yes)
        no_btn = box.button(QMessageBox.StandardButton.No)
        if yes_btn:
            yes_btn.setText("예")
        if no_btn:
            no_btn.setText("아니오")
        box.setStyleSheet("""
            QMessageBox { background-color: #182234; border: 1.5px solid #2D3E5B; border-radius: 10px; font-family: 'Pretendard', 'Malgun Gothic', '맑은 고딕', 'Segoe UI', sans-serif; }
            QLabel { color: #FFFFFF; font-size: 14px; font-weight: 600; }
            QPushButton { background-color: #243247; color: #F8FAFC; font-size: 13px; font-weight: 600; border: 1px solid #3D5174; border-radius: 6px; padding: 7px 20px; min-width: 68px; }
            QPushButton:hover { background-color: #33435C; color: #FFFFFF; border-color: #38BDF8; }
        """)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _on_save_new_profile(self):
        dlg = DarkInputDialog(self, "새 프로필 저장", "저장할 프로필 이름을 입력하세요 (최대 25자):")
        if dlg.exec() == QDialog.DialogCode.Accepted:
            pname = dlg.get_text().strip()
            # 입력값 검증: 빈 값 및 제어문자 방어
            pname = "".join(c for c in pname if c.isprintable()).strip()
            if not pname:
                self._show_dark_warning("경고", "유효한 프로필 이름을 입력해주세요.")
                return
            
            profiles = self.config.setdefault("profiles", {})
            if pname in profiles:
                if not self._show_dark_confirm("확인", f"'{pname}' 프로필이 이미 존재합니다.\n덮어쓰시겠습니까?"):
                    return

            profiles[pname] = config.get_current_profile_data(self.config)
            self.config["current_profile"] = pname
            config.save_config(self.config)
            self._refresh_profile_combo()
            self._show_dark_info("성공", f"'{pname}' 프로필이 안전하게 저장되었습니다!")

    def _on_overwrite_profile(self):
        cur_name = self.profile_combo.currentText()
        if not cur_name:
            return
        profiles = self.config.setdefault("profiles", {})
        profiles[cur_name] = config.get_current_profile_data(self.config)
        config.save_config(self.config)
        self._show_dark_info("성공", f"'{cur_name}' 프로필에 현재 설정값이 저장되었습니다!")

    def _on_delete_profile(self):
        cur_name = self.profile_combo.currentText()
        if cur_name == "기본":
            self._show_dark_warning("경고", "'기본' 프로필은 삭제할 수 없습니다.")
            return
        
        if self._show_dark_confirm("확인", f"'{cur_name}' 프로필을 정말 삭제하시겠습니까?"):
            profiles = self.config.get("profiles", {})
            if cur_name in profiles:
                del profiles[cur_name]
                self.config["current_profile"] = "기본"
                config.save_config(self.config)
                self._refresh_profile_combo()
                self._on_profile_selected("기본")

    # ========================================================
    # 이벤트 핸들러 및 슬롯
    # ========================================================
    def _toggle_tracking_clicked(self):
        new_state = self.start_btn.isChecked()
        self.tracker.set_tracking(new_state)
        self.sync_tracking_ui(new_state)

    @Slot(bool)
    def sync_tracking_ui(self, enabled):
        """전역 핫키(F12) 또는 버튼 클릭 시 UI 상태 100% 동기화"""
        self.start_btn.blockSignals(True)
        self.start_btn.setChecked(enabled)
        self.start_btn.blockSignals(False)
        
        cur_hk = str(self.config.get("tracking_toggle_key", "f12")).upper()
        if enabled:
            self.start_btn.setText(f"⏸   추적 일시정지 ({cur_hk})")
            self.btn_glow.setColor(QColor(239, 68, 68, 160))
            self.status_text.setText("상태: ● 추적 활성화 중 (코끝 추적 동작 중)")
            self.status_text.setStyleSheet("color: #34D399; font-size: 11px; font-weight: bold; margin-top: 4px;")
        else:
            self.start_btn.setText(f"▶   START TRACKING ({cur_hk})")
            self.btn_glow.setColor(QColor(16, 185, 129, 140))
            self.status_text.setText(f"상태: 비활성 ({cur_hk}를 누르거나 위 버튼을 클릭하여 추적 시작)")
            self.status_text.setStyleSheet("color: #64748B; font-size: 11px; font-weight: 500; margin-top: 4px;")
            config.trim_process_memory()

    @Slot(QImage, bool, int, int, int, int, int)
    def update_video_frame(self, q_img, tracking_enabled, nose_x, nose_y, fps, w, h):
        # 1. 창이 최소화되었거나 화면에 보이지 않을 때는 무거운 비디오 렌더링을 완전히 스킵 (CPU/GPU 절전)
        if self.isMinimized() or not self.isVisible():
            return

        # 2. Home 탭(인덱스 0)이 아닐 때는 비디오 렌더링을 완전히 스킵 (CPU/GPU 부하 0)
        if self.page_stack.currentIndex() != 0:
            return
            
        # 3. 메인 스레드가 이전 프레임 처리 중이면 신규 프레임을 드롭하여 Qt 큐 메모리 누적/프리징 방지
        if self._is_frame_busy:
            return
            
        self._is_frame_busy = True
        try:
            pixmap = QPixmap.fromImage(q_img)
            scaled_pix = pixmap.scaled(self.video_canvas.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
            self.video_canvas.setPixmap(scaled_pix)
            
            self.cam_fps_lbl.setText(f"FPS: {fps} | {w}x{h}")
        except Exception:
            pass
        finally:
            self._is_frame_busy = False

    # 슬라이더 변경 핸들러들
    def _on_sx_changed(self, val):
        self.config["sensitivity_x"] = val
        self.sx_badge.setText(str(val))
        config.save_config(self.config)

    def _on_sy_changed(self, val):
        self.config["sensitivity_y"] = val
        self.sy_badge.setText(str(val))
        config.save_config(self.config)

    def _on_th_changed(self, val):
        self.config["motion_threshold"] = val
        self.th_badge.setText(str(val))
        config.save_config(self.config)

    def _on_sm_changed(self, val):
        self.config["smoothing"] = val
        self.sm_badge.setText(str(val))
        config.save_config(self.config)

    def _on_accel_changed(self, val):
        self.config["acceleration"] = val
        self.acc_badge.setText(str(val))
        if hasattr(self.tracker, "yunet_filter"):
            self.tracker.yunet_filter._build_accel_array()
        config.save_config(self.config)

    def _on_ci_changed(self, val):
        self.config["correction_interval"] = val
        self.ci_badge.setText(str(val))
        config.save_config(self.config)

    def _on_il_changed(self, val):
        real_val = round(val / 10.0, 1)
        self.config["illumination_threshold"] = real_val
        self.il_badge.setText(f"{real_val:.1f}")
        config.save_config(self.config)

    def _on_sp_changed(self, val):
        real_val = round(val / 10.0, 1)
        self.config["spike_threshold"] = real_val
        self.sp_badge.setText(f"{real_val:.1f}px")
        config.save_config(self.config)

    def _on_camera_changed(self, combo_idx):
        if combo_idx < 0 or combo_idx >= len(self.camera_device_list):
            return
        cid, cname = self.camera_device_list[combo_idx]
        if cid != self.config.get("camera_id", 0):
            print(f"[카메라 전환] 장치 선택: {cname} (DSHOW ID: {cid})")
            self.config["camera_id"] = cid
            config.save_config(self.config)
            
            # 추적 기능이 켜진 상태(START TRACKING)에서 카메라를 변경하더라도
            # 추적 플래그(is_tracking)는 끄지 않고 그대로 유지!
            # 새 카메라 영상에서 얼굴을 즉시 새로 잡도록 트래킹 내부 좌표만 안전하게 리셋.
            if self.tracker:
                self.tracker.reset_tracking_state()
            self._restart_camera()



    def _open_cam_adv_settings(self):
        if self.tracker:
            self.tracker.open_camera_settings_dialog()

    def _on_reset_defaults(self):
        defaults = config.DEFAULT_PROFILE_DATA.copy()
        for k, v in defaults.items():
            self.config[k] = v
        config.save_config(self.config)
        
        self._apply_motion_sliders_silently(defaults)
        
        if hasattr(self.tracker, "yunet_filter"):
            self.tracker.yunet_filter.config = self.config
            self.tracker.yunet_filter.reset()
            self.tracker.yunet_filter._build_accel_array()

    def _on_auto_start_win_toggled(self, checked):
        """윈도우 시작 시 최고 권한 자동 실행 토글 및 작업 스케줄러 동기화"""
        success = set_auto_start_windows(checked, allow_uac_prompt=True)
        if success:
            self.config["auto_start_windows"] = checked
            config.save_config(self.config)
            print(f"[FaceTracker] 윈도우 시작 시 최고 권한 실행 설정이 {'등록' if checked else '해제'}되었습니다.")
        else:
            # UAC 승인 취소 등 실패 시 체크박스 상태를 원복하여 실제 OS 상태와 일치시킴
            self.auto_start_win_chk.blockSignals(True)
            self.auto_start_win_chk.setChecked(not checked)
            self.auto_start_win_chk.blockSignals(False)
            print("[FaceTracker] 윈도우 시작 시 실행 설정 변경이 취소되었거나 실패했습니다.")

    def _on_relaunch_as_admin(self):
        """현재 실행 중인 일반 권한 인스턴스를 관리자 권한(UIPI 돌파)으로 즉시 재시작"""
        if launch_elevated_instance():
            # 새 관리자 권한 인스턴스가 카메라와 클릭바를 깨끗하게 점유하도록 현재 창 종료
            self.close()
        else:
            self._show_dark_warning("안내", "관리자 권한 승인이 취소되어 현재 권한으로 계속 실행합니다.")

    def _restart_camera(self):
        if self.tracker:
            self.tracker.restart_camera()

    _QT_KEY_NAME_MAP = {
        Qt.Key.Key_F1: "f1", Qt.Key.Key_F2: "f2", Qt.Key.Key_F3: "f3", Qt.Key.Key_F4: "f4",
        Qt.Key.Key_F5: "f5", Qt.Key.Key_F6: "f6", Qt.Key.Key_F7: "f7", Qt.Key.Key_F8: "f8",
        Qt.Key.Key_F9: "f9", Qt.Key.Key_F10: "f10", Qt.Key.Key_F11: "f11", Qt.Key.Key_F12: "f12",
        Qt.Key.Key_F13: "f13", Qt.Key.Key_F14: "f14", Qt.Key.Key_F15: "f15", Qt.Key.Key_F16: "f16",
        Qt.Key.Key_F17: "f17", Qt.Key.Key_F18: "f18", Qt.Key.Key_F19: "f19", Qt.Key.Key_F20: "f20",
        Qt.Key.Key_F21: "f21", Qt.Key.Key_F22: "f22", Qt.Key.Key_F23: "f23", Qt.Key.Key_F24: "f24",
        Qt.Key.Key_Space: "space", Qt.Key.Key_Return: "enter", Qt.Key.Key_Enter: "enter",
        Qt.Key.Key_Tab: "tab", Qt.Key.Key_Backspace: "backspace", Qt.Key.Key_Delete: "delete",
        Qt.Key.Key_Insert: "insert", Qt.Key.Key_Home: "home", Qt.Key.Key_End: "end",
        Qt.Key.Key_PageUp: "page_up", Qt.Key.Key_PageDown: "page_down",
        Qt.Key.Key_Up: "up", Qt.Key.Key_Down: "down", Qt.Key.Key_Left: "left", Qt.Key.Key_Right: "right",
        Qt.Key.Key_Pause: "pause", Qt.Key.Key_CapsLock: "caps_lock",
        Qt.Key.Key_NumLock: "num_lock", Qt.Key.Key_ScrollLock: "scroll_lock",
        Qt.Key.Key_Print: "print_screen",
        Qt.Key.Key_Control: "ctrl", Qt.Key.Key_Alt: "alt", Qt.Key.Key_Shift: "shift",
    }

    def _start_hotkey_recording(self):
        """Qt 메인 UI 스레드 내에서 안전하게 단축키를 입력받습니다 (pynput 전역 훅 및 스레드 충돌 100% 제거)."""
        if self.is_recording_hotkey:
            self._finish_hotkey_recording(None)
            return
        self.is_recording_hotkey = True
        self.hotkey_btn.setText("원하는 키를 누르세요 (ESC 취소)")
        self.hotkey_btn.setStyleSheet("background-color: #D97706; color: #FFFFFF;")
        self.setFocus()
        self.grabKeyboard()

    def _finish_hotkey_recording(self, k_name):
        self.is_recording_hotkey = False
        try:
            self.releaseKeyboard()
        except Exception:
            pass
        self.hotkey_btn.setText("단축키 변경")
        self.hotkey_btn.setStyleSheet("")
        if k_name:
            self.config["tracking_toggle_key"] = k_name
            config.save_config(self.config)
            self.hk_info_lbl.setText(f"단축키: {k_name.upper()}")
            self.sc_key_lbl.setText(f"[{k_name.upper()}]")
            self.sync_tracking_ui(self.start_btn.isChecked())

    def keyPressEvent(self, event):
        if self.is_recording_hotkey:
            qt_key = event.key()
            if qt_key == Qt.Key.Key_Escape:
                self._finish_hotkey_recording(None)
                event.accept()
                return
            k_name = self._QT_KEY_NAME_MAP.get(qt_key, "")
            if not k_name:
                if Qt.Key.Key_A <= qt_key <= Qt.Key.Key_Z:
                    k_name = chr(qt_key).lower()
                elif Qt.Key.Key_0 <= qt_key <= Qt.Key.Key_9:
                    k_name = chr(qt_key)
                else:
                    txt = event.text().strip().lower()
                    if len(txt) == 1 and txt.isprintable():
                        k_name = txt
            if k_name:
                self._finish_hotkey_recording(k_name)
                event.accept()
                return
        super().keyPressEvent(event)

    # ========================================================
    # 머무름 클릭 바(Click Bar) 수명주기 관리 (FindWindowW 완전 배제 · 커널 동기화)
    # ========================================================
    def _launch_click_bar(self):
        # 1. 직속 자식 프로세스 또는 커널 Mutex로 중복 실행 여부 0ms 비블로킹 확인 (FindWindowW 완전 제거)
        if self.click_bar_process is not None and self.click_bar_process.poll() is None:
            return
        if _is_click_bar_mutex_alive():
            return
        
        base_dir = config.get_base_dir()
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0

        try:
            # 1. 배포 환경 최우선: FaceTracker.exe 자체 인자 호출 (--click-bar)
            #    중계 런처를 거치지 않고 직접 직속 자식 프로세스로 띄워 1:1 프로세스 라이프사이클 제어
            #    (부모 FaceTracker가 관리자 권한이면 자식 ClickBar도 자동으로 관리자 권한 상속)
            ft_exe = os.path.join(base_dir, "FaceTracker.exe")
            if os.path.exists(ft_exe):
                self.click_bar_process = subprocess.Popen(
                    [ft_exe, "--click-bar"],
                    cwd=base_dir,
                    creationflags=flags
                )
                print(f"[FaceTracker] FaceTracker.exe --click-bar 직속 구동 완료: {ft_exe}")
                return

            # 2. ClickBar.exe 단독 바이너리가 있는 경우
            cb_exe = os.path.join(base_dir, "ClickBar.exe")
            if os.path.exists(cb_exe):
                self.click_bar_process = subprocess.Popen(
                    [cb_exe],
                    cwd=base_dir,
                    creationflags=flags
                )
                print(f"[FaceTracker] ClickBar.exe 구동 완료: {cb_exe}")
                return

            # 3. 개발 환경 Fallback: Python 인터프리터로 click_bar.py 직접 실행
            py_path = os.path.join(base_dir, "click_bar.py")
            if not os.path.exists(py_path):
                parent_dir = os.path.dirname(base_dir)
                alt_py = os.path.join(parent_dir, "click_bar.py")
                if os.path.exists(alt_py):
                    py_path = alt_py
                    base_dir = parent_dir

            import shutil
            python_candidates = [
                r"D:\Program Files\Python\pythonw.exe",
                r"D:\Program Files\Python\python.exe",
                shutil.which("pythonw"),
                shutil.which("python"),
            ]
            if "python" in os.path.basename(sys.executable).lower():
                pyw_near = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
                if os.path.exists(pyw_near):
                    python_candidates.insert(0, pyw_near)
                python_candidates.insert(0, sys.executable)

            found_py = None
            for cand in python_candidates:
                if cand and os.path.exists(cand):
                    found_py = cand
                    break

            if found_py and os.path.exists(py_path):
                self.click_bar_process = subprocess.Popen(
                    [found_py, py_path],
                    cwd=base_dir,
                    creationflags=flags
                )
                print(f"[FaceTracker] 머무름 클릭 바(Click Bar) 개발 스크립트 구동 완료! ({found_py})")
            else:
                self.click_bar_process = subprocess.Popen(["pythonw", "click_bar.py"], cwd=base_dir, shell=True)
        except Exception as e:
            print(f"[FaceTracker] 클릭바 실행 실패: {e}")

    def _terminate_click_bar(self):
        """FindWindowW 창 순회 없이 커널 Event 신호 및 자식 프로세스 핸들로 클릭바를 즉시 안전 종료"""
        import ctypes
        user32 = ctypes.windll.user32
        MOUSEEVENTF_LEFTUP = 0x0004
        MOUSEEVENTF_RIGHTUP = 0x0010

        # 마우스 드래그 잠금 해제 (클릭바 종료 시 마우스 좌/우클릭 고착 방지)
        try:
            user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
        except Exception:
            pass

        # 1. 커널 Event 신호로 정상 종료 유도 (외부 단독 실행된 ClickBar 포함, FindWindowW 0회 호출)
        _signal_click_bar_shutdown()

        # 2. 관리 중인 직속 서브프로세스 핸들 대기 후 필요 시 즉시 종료
        if self.click_bar_process is not None:
            try:
                self.click_bar_process.wait(timeout=0.35)
            except Exception:
                try:
                    self.click_bar_process.kill()
                except Exception:
                    pass
            self.click_bar_process = None

        print("[FaceTracker] 머무름 클릭 바(Click Bar)가 완벽하게 종료되었습니다.")

    def _on_settings_click_bar_toggled(self, checked):
        """Settings 페이지의 '앱 실행 시 클릭바 실행' 설정 핸들러 (다음 시작 시 적용, 현재 프로세스는 건드리지 않음)"""
        self.config["enable_click_bar"] = checked
        config.save_config(self.config)
        print(f"[FaceTracker] 시작 시 클릭바 자동 실행 설정 저장됨: {checked} (현재 실행 상태는 변경되지 않음)")

    def _on_auto_start_tracking_toggled(self, checked):
        """Settings 페이지의 '앱 실행 시 추적기 실행' 설정 핸들러 (다음 시작 시 적용)"""
        self.config["auto_start_tracking"] = checked
        config.save_config(self.config)
        print(f"[FaceTracker] 시작 시 추적기 자동 실행 설정 저장됨: {checked}")

    def _on_close_clickbar_on_exit_toggled(self, checked):
        """Settings 페이지의 '페이스 트래커 닫을 때 클릭바도 같이 닫기' 설정 핸들러"""
        self.config["close_clickbar_on_exit"] = checked
        config.save_config(self.config)
        print(f"[FaceTracker] 페이스 트래커 종료 시 클릭바 함께 닫기 설정 저장됨: {checked}")

    def _on_start_minimized_toggled(self, checked):
        """Settings 페이지의 '앱 실행 시 창 최소화 상태로 시작' 설정 핸들러"""
        self.config["start_minimized"] = checked
        config.save_config(self.config)
        print(f"[FaceTracker] 앱 실행 시 최소화 시작 설정 저장됨: {checked}")

    def _on_click_bar_toggled(self, checked):
        """Home 페이지의 머무름 클릭 바 토글: 현재 클릭바 즉시 켜기/끄기 실시간 제어"""
        if checked:
            self._launch_click_bar()
        else:
            self._terminate_click_bar()

    def _check_click_bar_status(self):
        """
        FindWindowW 데스크톱 창 순회를 완전히 배제하고,
        직속 프로세스 핸들(poll) 및 커널 Mutex만으로 0.001ms 비블로킹 상태 동기화.
        아울러 중복 실행된 두 번째 인스턴스의 창 활성화 신호(Kernel Event)도 함께 수신합니다.
        """
        # 0. 두 번째 인스턴스가 창 활성화 신호를 보냈는지 0ms 비블로킹 확인
        if sys.platform == "win32" and self._show_event_handle:
            try:
                import ctypes
                from ctypes import wintypes
                kernel32 = ctypes.windll.kernel32
                kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
                kernel32.WaitForSingleObject.restype = wintypes.DWORD
                kernel32.ResetEvent.argtypes = [wintypes.HANDLE]
                kernel32.ResetEvent.restype = wintypes.BOOL
                if kernel32.WaitForSingleObject(self._show_event_handle, 0) == 0:
                    kernel32.ResetEvent(self._show_event_handle)
                    self.showNormal()
                    self.raise_()
                    self.activateWindow()
            except Exception:
                pass

        is_running = False
        if self.click_bar_process is not None and self.click_bar_process.poll() is None:
            is_running = True
        elif _is_click_bar_mutex_alive():
            is_running = True

        if not is_running:
            self.click_bar_process = None
            if hasattr(self, 'click_bar_chk') and self.click_bar_chk.isChecked():
                self.click_bar_chk.blockSignals(True)
                self.click_bar_chk.setChecked(False)
                self.click_bar_chk.blockSignals(False)

    def _apply_win32_taskbar_icon(self):
        """Windows 프레임리스 창에서 작업 표시줄 등록(WS_EX_APPWINDOW) 및 네이티브 아이콘(WM_SETICON)을 강제 보장"""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.GetWindowLongW.restype = wintypes.LONG
            user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
            user32.SetWindowLongW.restype = wintypes.LONG
            user32.SetWindowPos.argtypes = [
                wintypes.HWND, wintypes.HWND,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                wintypes.UINT
            ]
            user32.SetWindowPos.restype = wintypes.BOOL
            user32.LoadImageW.argtypes = [
                wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                ctypes.c_int, ctypes.c_int, wintypes.UINT
            ]
            user32.LoadImageW.restype = wintypes.HANDLE
            user32.SendMessageW.argtypes = [
                wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
            ]
            user32.SendMessageW.restype = ctypes.c_ssize_t
            user32.GetSystemMetrics.argtypes = [ctypes.c_int]
            user32.GetSystemMetrics.restype = ctypes.c_int

            hwnd = int(self.winId())
            if not hwnd:
                return

            GWL_STYLE = -16
            GWL_EXSTYLE = -20
            WS_MINIMIZEBOX = 0x00020000
            WS_EX_TOOLWINDOW = 0x00000080
            WS_EX_APPWINDOW = 0x00040000
            SWP_NOSIZE = 0x0001
            SWP_NOMOVE = 0x0002
            SWP_NOZORDER = 0x0004
            SWP_NOACTIVATE = 0x0010
            SWP_FRAMECHANGED = 0x0020
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x0010
            WM_SETICON = 0x0080
            ICON_SMALL = 0
            ICON_BIG = 1
            SM_CXICON = 11
            SM_CYICON = 12
            SM_CXSMICON = 49
            SM_CYSMICON = 50

            style = user32.GetWindowLongW(hwnd, GWL_STYLE)
            new_style = style | WS_MINIMIZEBOX
            ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            new_ex_style = (ex_style | WS_EX_APPWINDOW) & ~WS_EX_TOOLWINDOW

            if (new_style != style) or (new_ex_style != ex_style) or (not self._taskbar_style_applied):
                if new_style != style:
                    user32.SetWindowLongW(hwnd, GWL_STYLE, new_style)
                if new_ex_style != ex_style:
                    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_ex_style)
                user32.SetWindowPos(
                    hwnd, 0, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED
                )
                self._taskbar_style_applied = True

            if self._ico_path and os.path.exists(self._ico_path):
                if not self._win_icon_big:
                    self._win_icon_big = user32.LoadImageW(
                        None, self._ico_path, IMAGE_ICON,
                        user32.GetSystemMetrics(SM_CXICON),
                        user32.GetSystemMetrics(SM_CYICON),
                        LR_LOADFROMFILE
                    )
                if not self._win_icon_small:
                    self._win_icon_small = user32.LoadImageW(
                        None, self._ico_path, IMAGE_ICON,
                        user32.GetSystemMetrics(SM_CXSMICON),
                        user32.GetSystemMetrics(SM_CYSMICON),
                        LR_LOADFROMFILE
                    )
                if self._win_icon_big:
                    user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, self._win_icon_big)
                if self._win_icon_small:
                    user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, self._win_icon_small)
        except Exception as e:
            print(f"[FaceTracker] 작업 표시줄 아이콘 적용 경고: {e}")

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_win32_taskbar_icon()

    def changeEvent(self, event):
        """창이 최소화될 때 UI 렌더링 캐시 및 비디오 버퍼를 즉시 OS에 반환하여 백그라운드 메모리 극소화"""
        if event.type() == QEvent.Type.WindowStateChange:
            if self.isMinimized():
                config.trim_process_memory()
        super().changeEvent(event)

    def closeEvent(self, event):
        """창 종료 시 웹캠 장치 점유를 완전히 해제하고 백그라운드 스레드를 안전하게 종료합니다."""
        print("[FaceTracker] 애플리케이션 종료 절차 시작...")
        # 1. 클릭바 서브프로세스 안전 종료 (설정 활성화 시에만 종료)
        if self.config.get("close_clickbar_on_exit", True):
            self._terminate_click_bar()
        else:
            print("[FaceTracker] '페이스 트래커 닫을 때 클릭바도 같이 닫기' 설정이 꺼져 있어 클릭바를 유지합니다.")

        # 2. 단축키 녹음 중이면 키보드 그랩 해제
        if self.is_recording_hotkey:
            self._finish_hotkey_recording(None)

        # 3. 트래커 스레드 및 웹캠 하드웨어 락 해제
        if self.tracker:
            try:
                self.tracker.stop_tracker()
                if self.tracker.cap and self.tracker.cap.isOpened():
                    self.tracker.cap.release()
                    print("[카메라] 웹캠 장치 점유가 안전하게 해제되었습니다.")
            except Exception as e:
                print(f"[카메라] 장치 해제 중 오류: {e}")
                
        # 4. 네이티브 Win32 아이콘 핸들 정리
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes
                user32 = ctypes.windll.user32
                user32.DestroyIcon.argtypes = [wintypes.HICON]
                user32.DestroyIcon.restype = wintypes.BOOL
                if self._win_icon_big:
                    user32.DestroyIcon(self._win_icon_big)
                    self._win_icon_big = None
                if self._win_icon_small:
                    user32.DestroyIcon(self._win_icon_small)
                    self._win_icon_small = None
            except Exception:
                pass

        config.trim_process_memory()
        event.accept()

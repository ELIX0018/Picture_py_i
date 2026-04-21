import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext, filedialog
from urllib import request, error
from urllib.parse import urljoin, urlparse
from html.parser import HTMLParser
from io import BytesIO
import re
import os
import tempfile
import uuid
import shutil
import atexit
import struct
import ctypes
from ctypes import wintypes
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from queue import Queue
import time

try:
    from PIL import Image, ImageTk
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False
    Image = None
    ImageTk = None

class ImageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = []
    
    def handle_starttag(self, tag, attrs):
        if tag == 'img':
            for attr, value in attrs:
                if attr in ('src', 'data-src', 'data-original'):
                    if value and value not in self.images:
                        self.images.append(value)

class GDIPlusImageLoader:
    GdiplusStartupInput = None
    GdiplusStartup = None
    GdiplusShutdown = None
    GdipCreateBitmapFromFile = None
    GdipCreateBitmapFromStream = None
    GdipDisposeImage = None
    GdipGetImageWidth = None
    GdipGetImageHeight = None
    GdipCreateHBITMAPFromBitmap = None
    _initialized = False
    _token = None
    
    @classmethod
    def _init_gdiplus(cls):
        if cls._initialized:
            return True
        
        try:
            gdiplus = ctypes.windll.gdiplus
            
            class GdiplusStartupInput(ctypes.Structure):
                _fields_ = [
                    ('GdiplusVersion', wintypes.UINT),
                    ('DebugEventCallback', ctypes.c_void_p),
                    ('SuppressBackgroundThread', wintypes.BOOL),
                    ('SuppressExternalCodecs', wintypes.BOOL)
                ]
            
            cls.GdiplusStartupInput = GdiplusStartupInput
            cls.GdiplusStartup = gdiplus.GdiplusStartup
            cls.GdiplusStartup.argtypes = [
                ctypes.POINTER(wintypes.ULONG),
                ctypes.POINTER(GdiplusStartupInput),
                ctypes.c_void_p
            ]
            
            cls.GdiplusShutdown = gdiplus.GdiplusShutdown
            cls.GdiplusShutdown.argtypes = [wintypes.ULONG]
            
            cls.GdipCreateBitmapFromFile = gdiplus.GdipCreateBitmapFromFile
            cls.GdipCreateBitmapFromFile.argtypes = [
                ctypes.c_wchar_p,
                ctypes.POINTER(ctypes.c_void_p)
            ]
            
            cls.GdipCreateBitmapFromStream = gdiplus.GdipCreateBitmapFromStream
            cls.GdipCreateBitmapFromStream.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_void_p)
            ]
            
            cls.GdipDisposeImage = gdiplus.GdipDisposeImage
            cls.GdipDisposeImage.argtypes = [ctypes.c_void_p]
            
            cls.GdipGetImageWidth = gdiplus.GdipGetImageWidth
            cls.GdipGetImageWidth.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.UINT)]
            
            cls.GdipGetImageHeight = gdiplus.GdipGetImageHeight
            cls.GdipGetImageHeight.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.UINT)]
            
            cls.GdipCreateHBITMAPFromBitmap = gdiplus.GdipCreateHBITMAPFromBitmap
            cls.GdipCreateHBITMAPFromBitmap.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(wintypes.HBITMAP),
                wintypes.COLORREF
            ]
            
            token = wintypes.ULONG()
            startup_input = GdiplusStartupInput()
            startup_input.GdiplusVersion = 1
            startup_input.DebugEventCallback = None
            startup_input.SuppressBackgroundThread = False
            startup_input.SuppressExternalCodecs = False
            
            status = cls.GdiplusStartup(ctypes.byref(token), ctypes.byref(startup_input), None)
            if status == 0:
                cls._token = token
                cls._initialized = True
                return True
            else:
                return False
                
        except Exception as e:
            return False
    
    @classmethod
    def shutdown(cls):
        if cls._initialized and cls._token is not None:
            try:
                cls.GdiplusShutdown(cls._token)
            except:
                pass
            cls._initialized = False
            cls._token = None
    
    @classmethod
    def load_image(cls, file_path):
        if not cls._init_gdiplus():
            return None, None, None
        
        try:
            bitmap = ctypes.c_void_p()
            file_path_w = ctypes.c_wchar_p(file_path)
            
            status = cls.GdipCreateBitmapFromFile(file_path_w, ctypes.byref(bitmap))
            if status != 0 or not bitmap:
                return None, None, None
            
            width = wintypes.UINT()
            height = wintypes.UINT()
            cls.GdipGetImageWidth(bitmap, ctypes.byref(width))
            cls.GdipGetImageHeight(bitmap, ctypes.byref(height))
            
            hbitmap = wintypes.HBITMAP()
            background = wintypes.COLORREF(0xFFFFFF)
            status = cls.GdipCreateHBITMAPFromBitmap(bitmap, ctypes.byref(hbitmap), background)
            
            cls.GdipDisposeImage(bitmap)
            
            if status != 0:
                return None, None, None
            
            return hbitmap, width.value, height.value
            
        except Exception as e:
            return None, None, None
    
    @classmethod
    def hbitmap_to_photoimage(cls, hbitmap, width, height):
        try:
            class BITMAPINFOHEADER(ctypes.Structure):
                _fields_ = [
                    ('biSize', wintypes.DWORD),
                    ('biWidth', wintypes.LONG),
                    ('biHeight', wintypes.LONG),
                    ('biPlanes', wintypes.WORD),
                    ('biBitCount', wintypes.WORD),
                    ('biCompression', wintypes.DWORD),
                    ('biSizeImage', wintypes.DWORD),
                    ('biXPelsPerMeter', wintypes.LONG),
                    ('biYPelsPerMeter', wintypes.LONG),
                    ('biClrUsed', wintypes.DWORD),
                    ('biClrImportant', wintypes.DWORD)
                ]
            
            class BITMAPINFO(ctypes.Structure):
                _fields_ = [
                    ('bmiHeader', BITMAPINFOHEADER),
                    ('bmiColors', wintypes.DWORD * 3)
                ]
            
            gdi32 = ctypes.windll.gdi32
            user32 = ctypes.windll.user32
            
            hdc = user32.GetDC(None)
            
            bmi = BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = width
            bmi.bmiHeader.biHeight = -height
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = 0
            
            image_size = width * height * 4
            image_buffer = ctypes.create_string_buffer(image_size)
            
            result = gdi32.GetDIBits(
                hdc, hbitmap, 0, height,
                image_buffer, ctypes.byref(bmi), 0
            )
            
            if result == 0:
                user32.ReleaseDC(None, hdc)
                gdi32.DeleteObject(hbitmap)
                return None
            
            ppm_data = f'P6\n{width} {height}\n255\n'.encode()
            rgb_data = bytearray()
            for i in range(height):
                for j in range(width):
                    idx = (i * width + j) * 4
                    b = image_buffer[idx]
                    g = image_buffer[idx + 1]
                    r = image_buffer[idx + 2]
                    rgb_data.extend([r, g, b])
            
            ppm_data += bytes(rgb_data)
            
            temp_ppm = BytesIO(ppm_data)
            
            try:
                if PIL_AVAILABLE:
                    pil_img = Image.open(temp_ppm)
                    photo = ImageTk.PhotoImage(pil_img)
                else:
                    photo = tk.PhotoImage(data=temp_ppm.getvalue())
            except:
                temp_ppm_path = os.path.join(tempfile.gettempdir(), f'temp_{uuid.uuid4()}.ppm')
                with open(temp_ppm_path, 'wb') as f:
                    f.write(ppm_data)
                photo = tk.PhotoImage(file=temp_ppm_path)
                try:
                    os.remove(temp_ppm_path)
                except:
                    pass
            
            user32.ReleaseDC(None, hdc)
            gdi32.DeleteObject(hbitmap)
            
            return photo
            
        except Exception as e:
            try:
                gdi32 = ctypes.windll.gdi32
                gdi32.DeleteObject(hbitmap)
            except:
                pass
            return None

def open_with_system_viewer(file_path):
    try:
        os.startfile(file_path)
        return True
    except:
        try:
            import subprocess
            subprocess.Popen(['start', '', file_path], shell=True)
            return True
        except:
            return False

class ImagePreviewWindow(tk.Toplevel):
    temp_dir = None
    
    @classmethod
    def get_temp_dir(cls):
        if cls.temp_dir is None:
            cls.temp_dir = tempfile.mkdtemp(prefix="img_crawler_")
        return cls.temp_dir
    
    def __init__(self, parent, image_url, base_url):
        super().__init__(parent)
        self.title("图片预览")
        self.geometry("800x600")
        self.minsize(400, 300)
        
        self.image_url = image_url
        self.base_url = base_url
        self.full_url = self.get_full_url()
        self.local_file_path = None
        self.photo = None
        self.pil_image = None
        
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        
        self.create_widgets()
        self.download_and_show_image()
        
    def get_full_url(self):
        parsed = urlparse(self.image_url)
        if parsed.scheme:
            return self.image_url
        return urljoin(self.base_url, self.image_url)
    
    def get_file_extension(self):
        parsed = urlparse(self.full_url)
        path = parsed.path.lower()
        if path.endswith('.png'):
            return '.png'
        elif path.endswith('.jpg') or path.endswith('.jpeg'):
            return '.jpg'
        elif path.endswith('.gif'):
            return '.gif'
        elif path.endswith('.bmp'):
            return '.bmp'
        elif path.endswith('.webp'):
            return '.webp'
        else:
            return '.tmp'
    
    def create_widgets(self):
        self.info_frame = ttk.Frame(self, padding=10)
        self.info_frame.pack(fill=tk.X)
        
        ttk.Label(self.info_frame, text="图片URL:").pack(anchor=tk.W)
        self.url_label = ttk.Label(self.info_frame, text=self.full_url, wraplength=750, foreground="blue")
        self.url_label.pack(anchor=tk.W)
        
        ttk.Label(self.info_frame, text="本地路径:").pack(anchor=tk.W, pady=(5, 0))
        self.path_label = ttk.Label(self.info_frame, text="准备下载...", wraplength=750, foreground="green")
        self.path_label.pack(anchor=tk.W)
        
        self.canvas_frame = ttk.Frame(self)
        self.canvas_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)
        
        self.scroll_y = ttk.Scrollbar(self.canvas_frame, orient=tk.VERTICAL)
        self.scroll_y.pack(side=tk.RIGHT, fill=tk.Y)
        
        self.scroll_x = ttk.Scrollbar(self.canvas_frame, orient=tk.HORIZONTAL)
        self.scroll_x.pack(side=tk.BOTTOM, fill=tk.X)
        
        self.canvas = tk.Canvas(self.canvas_frame, bg='#f0f0f0',
                                xscrollcommand=self.scroll_x.set,
                                yscrollcommand=self.scroll_y.set)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        self.scroll_y.config(command=self.canvas.yview)
        self.scroll_x.config(command=self.canvas.xview)
        
        self.status_label = ttk.Label(self, text="正在下载图片...", padding=10)
        self.status_label.pack(fill=tk.X)
        
        button_frame = ttk.Frame(self, padding=10)
        button_frame.pack(fill=tk.X)
        
        ttk.Button(button_frame, text="复制图片URL", command=self.copy_url).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="打开图片所在文件夹", command=self.open_folder).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="在浏览器中打开", command=self.open_in_browser).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="关闭", command=self.on_close).pack(side=tk.RIGHT, padx=5)
    
    def download_and_show_image(self):
        self.after(100, self._do_download)
    
    def _do_download(self):
        try:
            self.status_label.config(text="正在连接服务器...")
            self.update()
            
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
                'Accept': 'image/webp,image/apng,image/*,*/*;q=0.8',
                'Referer': self.base_url
            }
            req = request.Request(self.full_url, headers=headers)
            
            self.status_label.config(text="正在下载图片...")
            self.update()
            
            with request.urlopen(req, timeout=60) as response:
                image_data = response.read()
            
            temp_dir = self.get_temp_dir()
            file_ext = self.get_file_extension()
            unique_name = str(uuid.uuid4()) + file_ext
            self.local_file_path = os.path.join(temp_dir, unique_name)
            
            with open(self.local_file_path, 'wb') as f:
                f.write(image_data)
            
            self.path_label.config(text=self.local_file_path)
            file_size = len(image_data)
            if file_size < 1024:
                size_text = f"{file_size} 字节"
            elif file_size < 1024 * 1024:
                size_text = f"{file_size / 1024:.1f} KB"
            else:
                size_text = f"{file_size / (1024 * 1024):.1f} MB"
            
            self.status_label.config(text=f"已下载: {size_text}，正在加载图片...")
            self.update()
            
            self._load_image_from_file(image_data)
            
        except error.HTTPError as e:
            error_msg = f"HTTP错误: {e.code} - {e.reason}"
            self.status_label.config(text=error_msg)
            self.path_label.config(text="下载失败")
        except error.URLError as e:
            error_msg = f"网络错误: {str(e.reason)}"
            self.status_label.config(text=error_msg)
            self.path_label.config(text="下载失败")
        except Exception as e:
            error_msg = f"下载失败: {str(e)}"
            self.status_label.config(text=error_msg)
            self.path_label.config(text="下载失败")
    
    def _load_image_from_file(self, image_data):
        load_success = False
        error_messages = []
        
        if PIL_AVAILABLE:
            try:
                self.status_label.config(text="正在使用PIL加载图片...")
                self.update()
                self.pil_image = Image.open(BytesIO(image_data))
                self.photo = ImageTk.PhotoImage(self.pil_image)
                self.image_width, self.image_height = self.pil_image.size
                load_success = True
            except Exception as e:
                error_messages.append(f"PIL加载失败: {str(e)}")
        
        if not load_success:
            try:
                self.status_label.config(text="正在使用Windows GDI+加载图片...")
                self.update()
                hbitmap, width, height = GDIPlusImageLoader.load_image(self.local_file_path)
                if hbitmap and width and height:
                    self.photo = GDIPlusImageLoader.hbitmap_to_photoimage(hbitmap, width, height)
                    if self.photo:
                        self.image_width = width
                        self.image_height = height
                        load_success = True
                    else:
                        error_messages.append("GDI+转换失败")
                else:
                    error_messages.append("GDI+加载失败")
            except Exception as e:
                error_messages.append(f"GDI+加载失败: {str(e)}")
        
        if not load_success:
            try:
                self.status_label.config(text="正在尝试原生加载...")
                self.update()
                self.photo = tk.PhotoImage(file=self.local_file_path)
                self.image_width = self.photo.width()
                self.image_height = self.photo.height()
                load_success = True
            except Exception as e:
                error_messages.append(f"原生加载失败: {str(e)}")
        
        if not load_success:
            try:
                import base64
                b64_data = base64.b64encode(image_data).decode('ascii')
                self.photo = tk.PhotoImage(data=b64_data)
                self.image_width = self.photo.width()
                self.image_height = self.photo.height()
                load_success = True
            except Exception as e:
                error_messages.append(f"Base64加载失败: {str(e)}")
        
        if load_success and self.photo:
            self.canvas.delete("all")
            self.canvas.create_image(0, 0, anchor=tk.NW, image=self.photo)
            self.canvas.config(scrollregion=self.canvas.bbox(tk.ALL))
            self.status_label.config(text=f"图片尺寸: {self.image_width} x {self.image_height} 像素")
        else:
            self.status_label.config(text="无法在程序内显示此图片")
            self.canvas.delete("all")
            
            self.canvas.create_text(
                400, 100,
                text="无法在程序内显示此图片格式",
                fill="red",
                justify=tk.CENTER,
                font=('Microsoft YaHei UI', 11, 'bold')
            )
            
            self.canvas.create_text(
                400, 140,
                text="支持的加载方式已全部尝试",
                fill="orange",
                justify=tk.CENTER
            )
            
            self.canvas.create_text(
                400, 200,
                text="解决方案：",
                fill="blue",
                justify=tk.CENTER,
                font=('Microsoft YaHei UI', 10, 'bold')
            )
            
            self.canvas.create_text(
                400, 240,
                text="1. 点击下方按钮使用系统默认图片查看器打开",
                fill="black",
                justify=tk.CENTER
            )
            
            self.canvas.create_text(
                400, 270,
                text="2. 或安装PIL/Pillow库以支持更多格式:\n   py -m pip install Pillow",
                fill="black",
                justify=tk.CENTER
            )
            
            btn_y = 320
            self.open_viewer_btn = ttk.Button(self.canvas_frame, text="使用系统图片查看器打开", 
                                               command=self._open_with_system_viewer)
            self.canvas.create_window(400, btn_y, window=self.open_viewer_btn)
            
            if error_messages:
                error_text = "\n".join(error_messages[:3])
                self.canvas.create_text(
                    400, 380,
                    text=f"详细错误信息:\n{error_text}",
                    fill="gray",
                    justify=tk.CENTER,
                    font=('Consolas', 8)
                )
    
    def _open_with_system_viewer(self):
        if self.local_file_path and os.path.exists(self.local_file_path):
            if open_with_system_viewer(self.local_file_path):
                self.status_label.config(text="已使用系统图片查看器打开")
            else:
                messagebox.showerror("错误", "无法打开系统图片查看器")
        else:
            messagebox.showwarning("提示", "图片文件不存在")
    
    def on_close(self):
        if self.local_file_path and os.path.exists(self.local_file_path):
            try:
                os.remove(self.local_file_path)
            except:
                pass
        
        self.photo = None
        self.pil_image = None
        self.destroy()
    
    def copy_url(self):
        self.clipboard_clear()
        self.clipboard_append(self.full_url)
        messagebox.showinfo("提示", "图片URL已复制到剪贴板")
    
    def open_folder(self):
        if self.local_file_path and os.path.exists(self.local_file_path):
            import subprocess
            folder_path = os.path.dirname(self.local_file_path)
            subprocess.Popen(f'explorer /select,"{self.local_file_path}"')
        else:
            messagebox.showwarning("提示", "图片文件不存在")
    
    def open_in_browser(self):
        import webbrowser
        webbrowser.open(self.full_url)
    
    @classmethod
    def cleanup_temp_dir(cls):
        if cls.temp_dir and os.path.exists(cls.temp_dir):
            try:
                shutil.rmtree(cls.temp_dir)
            except:
                pass

class ImageCrawlerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("网络图片提取器")
        self.root.geometry("1000x800")
        self.root.minsize(800, 600)
        
        self.base_url = ""
        self.images = []
        self.filtered_images = []
        self.selected_indices = set()
        self.is_all_selected = False
        
        self.download_queue = Queue()
        self.downloading = False
        self.download_thread = None
        self.download_success = 0
        self.download_failed = 0
        self.download_total = 0
        
        self.current_task = None
        
        self.create_widgets()
        self.setup_styles()
        
    def setup_styles(self):
        style = ttk.Style()
        style.configure('Title.TLabel', font=('Microsoft YaHei UI', 12, 'bold'))
        style.configure('Status.TLabel', font=('Microsoft YaHei UI', 9))
        style.configure('Filter.TLabelframe.Label', font=('Microsoft YaHei UI', 9, 'bold'))
        style.configure('Action.TButton', font=('Microsoft YaHei UI', 9), padding=5)
        
    def create_widgets(self):
        main_frame = ttk.Frame(self.root, padding=10)
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        title_label = ttk.Label(main_frame, text="网络图片提取器", style='Title.TLabel')
        title_label.pack(pady=(0, 10))
        
        url_frame = ttk.LabelFrame(main_frame, text="输入网址", padding=10)
        url_frame.pack(fill=tk.X, pady=5)
        
        url_row = ttk.Frame(url_frame)
        url_row.pack(fill=tk.X)
        
        ttk.Label(url_row, text="网址:").pack(side=tk.LEFT, padx=(0, 5))
        
        self.url_entry = ttk.Entry(url_row, width=60)
        self.url_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)
        self.url_entry.bind('<Return>', lambda e: self.start_crawl())
        
        self.crawl_btn = ttk.Button(url_row, text="获取图片", command=self.start_crawl, style='Action.TButton')
        self.crawl_btn.pack(side=tk.LEFT, padx=(5, 0))
        
        self.clear_btn = ttk.Button(url_row, text="清空", command=self.clear_all, style='Action.TButton')
        self.clear_btn.pack(side=tk.LEFT, padx=5)
        
        source_frame = ttk.LabelFrame(main_frame, text="网页源码", padding=10)
        source_frame.pack(fill=tk.BOTH, expand=True, pady=5)
        
        self.source_text = scrolledtext.ScrolledText(
            source_frame, wrap=tk.WORD, width=80, height=8,
            font=('Consolas', 9), state=tk.DISABLED
        )
        self.source_text.pack(fill=tk.BOTH, expand=True)
        
        self.source_text.tag_configure('img_tag', foreground='red', background='#FFF0F0', font=('Consolas', 9, 'bold'))
        self.source_text.tag_configure('img_url', foreground='blue', background='#F0F8FF', font=('Consolas', 9, 'underline'))
        self.source_text.tag_configure('img_attr', foreground='darkgreen', background='#F0FFF0', font=('Consolas', 9, 'bold'))
        
        filter_frame = ttk.LabelFrame(main_frame, text="链接筛选", padding=10)
        filter_frame.pack(fill=tk.X, pady=5)
        
        filter_row = ttk.Frame(filter_frame)
        filter_row.pack(fill=tk.X)
        
        ttk.Label(filter_row, text="关键词:").pack(side=tk.LEFT, padx=(0, 5))
        
        self.filter_entry = ttk.Entry(filter_row, width=30)
        self.filter_entry.pack(side=tk.LEFT, padx=5)
        self.filter_entry.bind('<Return>', lambda e: self.apply_filter())
        
        ttk.Label(filter_row, text="筛选模式:").pack(side=tk.LEFT, padx=(10, 5))
        
        self.filter_mode = tk.StringVar(value="include")
        self.filter_include = ttk.Radiobutton(filter_row, text="包含", value="include", variable=self.filter_mode)
        self.filter_include.pack(side=tk.LEFT, padx=2)
        
        self.filter_exclude = ttk.Radiobutton(filter_row, text="排除", value="exclude", variable=self.filter_mode)
        self.filter_exclude.pack(side=tk.LEFT, padx=2)
        
        self.filter_btn = ttk.Button(filter_row, text="应用筛选", command=self.apply_filter, style='Action.TButton')
        self.filter_btn.pack(side=tk.LEFT, padx=(10, 0))
        
        self.clear_filter_btn = ttk.Button(filter_row, text="清除筛选", command=self.clear_filter, style='Action.TButton')
        self.clear_filter_btn.pack(side=tk.LEFT, padx=5)
        
        result_frame = ttk.LabelFrame(main_frame, text="提取的图片链接 (共 0 张)", padding=10)
        result_frame.pack(fill=tk.BOTH, expand=True, pady=5)
        self.result_frame = result_frame
        
        header_frame = ttk.Frame(result_frame)
        header_frame.pack(fill=tk.X, pady=(0, 5))
        
        self.select_all_var = tk.BooleanVar(value=False)
        self.select_all_cb = ttk.Checkbutton(
            header_frame, text="全选", variable=self.select_all_var,
            command=self.on_select_all_toggle
        )
        self.select_all_cb.pack(side=tk.LEFT, padx=5)
        
        self.selected_count_label = ttk.Label(header_frame, text="已选择: 0 张")
        self.selected_count_label.pack(side=tk.LEFT, padx=(20, 5))
        
        tree_container = ttk.Frame(result_frame)
        tree_container.pack(fill=tk.BOTH, expand=True)
        
        columns = ('select', 'index', 'url')
        self.tree = ttk.Treeview(tree_container, columns=columns, show='headings', height=10)
        
        self.tree.heading('select', text='选择')
        self.tree.heading('index', text='序号')
        self.tree.heading('url', text='图片链接')
        
        self.tree.column('select', width=50, stretch=tk.NO, anchor=tk.CENTER)
        self.tree.column('index', width=50, stretch=tk.NO, anchor=tk.CENTER)
        self.tree.column('url', width=800, stretch=tk.YES, anchor=tk.W)
        
        scrollbar_y = ttk.Scrollbar(tree_container, orient=tk.VERTICAL, command=self.tree.yview)
        scrollbar_x = ttk.Scrollbar(result_frame, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=scrollbar_y.set, xscrollcommand=scrollbar_x.set)
        
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar_y.pack(side=tk.RIGHT, fill=tk.Y)
        scrollbar_x.pack(fill=tk.X, pady=(0, 0))
        
        self.tree.bind('<Button-1>', self.on_tree_click)
        self.tree.bind('<Double-1>', self.on_tree_double_click)
        self.tree.bind('<Return>', self.on_tree_double_click)
        
        action_frame = ttk.Frame(main_frame)
        action_frame.pack(fill=tk.X, pady=5)
        
        self.download_btn = ttk.Button(action_frame, text="下载选中图片", command=self.start_download, style='Action.TButton')
        self.download_btn.pack(side=tk.LEFT, padx=5)
        
        self.preview_btn = ttk.Button(action_frame, text="预览选中图片", command=self.preview_selected, style='Action.TButton')
        self.preview_btn.pack(side=tk.LEFT, padx=5)
        
        self.copy_selected_btn = ttk.Button(action_frame, text="复制选中链接", command=self.copy_selected_urls, style='Action.TButton')
        self.copy_selected_btn.pack(side=tk.LEFT, padx=5)
        
        status_frame = ttk.Frame(self.root)
        status_frame.pack(fill=tk.X, side=tk.BOTTOM)
        
        progress_frame = ttk.Frame(status_frame, padding=(10, 5, 10, 2))
        progress_frame.pack(fill=tk.X)
        
        self.progress_label = ttk.Label(progress_frame, text="就绪", style='Status.TLabel')
        self.progress_label.pack(side=tk.LEFT, padx=(0, 10))
        
        self.progress = ttk.Progressbar(progress_frame, mode='determinate', length=400)
        self.progress.pack(side=tk.LEFT, fill=tk.X, expand=True)
        
        self.progress_percent = ttk.Label(progress_frame, text="0%", style='Status.TLabel', width=8)
        self.progress_percent.pack(side=tk.LEFT, padx=(10, 0))
        
        self.status_label = ttk.Label(status_frame, text="就绪", style='Status.TLabel', relief=tk.SUNKEN, anchor=tk.W, padding=(10, 2))
        self.status_label.pack(fill=tk.X)
        
    def start_crawl(self):
        url = self.url_entry.get().strip()
        if not url:
            messagebox.showwarning("提示", "请输入网址")
            return
        
        if not url.startswith(('http://', 'https://')):
            url = 'https://' + url
            self.url_entry.delete(0, tk.END)
            self.url_entry.insert(0, url)
        
        self.base_url = url
        self.crawl_btn.config(state=tk.DISABLED)
        self.filter_btn.config(state=tk.DISABLED)
        self.download_btn.config(state=tk.DISABLED)
        
        self.current_task = 'crawl'
        self.update_progress(0, 0, "正在连接...")
        self.progress.config(mode='indeterminate')
        self.progress.start()
        
        self.root.after(100, lambda: self.do_crawl(url))
        
    def do_crawl(self, url):
        try:
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
            }
            req = request.Request(url, headers=headers)
            
            self.update_progress(0, 0, "正在获取网页内容...")
            with request.urlopen(req, timeout=30) as response:
                content_type = response.headers.get('Content-Type', '')
                if 'charset=' in content_type:
                    charset = content_type.split('charset=')[-1].split(';')[0]
                else:
                    charset = 'utf-8'
                
                html_content = response.read()
                try:
                    html_text = html_content.decode(charset)
                except:
                    try:
                        html_text = html_content.decode('gbk')
                    except:
                        html_text = html_content.decode('utf-8', errors='ignore')
            
            self.source_text.config(state=tk.NORMAL)
            self.source_text.delete(1.0, tk.END)
            self.source_text.insert(tk.END, html_text)
            self.source_text.config(state=tk.DISABLED)
            
            self.update_progress(0, 0, "正在高亮图片链接...")
            self.root.update()
            self.highlight_image_links()
            
            self.update_progress(0, 0, "正在提取图片链接...")
            self.images = []
            self.filtered_images = []
            self.selected_indices = set()
            self.is_all_selected = False
            self.select_all_var.set(False)
            
            parser = ImageParser()
            parser.feed(html_text)
            self.images = parser.images
            
            img_pattern = re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.IGNORECASE)
            for match in img_pattern.finditer(html_text):
                img_url = match.group(1)
                if img_url and img_url not in self.images:
                    self.images.append(img_url)
            
            self.filtered_images = self.images.copy()
            self.update_image_list()
            
            self.status_label.config(text=f"完成！共找到 {len(self.images)} 张图片")
            self.update_progress(100, 100, "完成")
            
        except error.HTTPError as e:
            error_msg = f"HTTP错误: {e.code} - {e.reason}"
            self.status_label.config(text=error_msg)
            self.update_progress(0, 0, error_msg)
            messagebox.showerror("错误", error_msg)
        except error.URLError as e:
            error_msg = f"网络错误: {str(e.reason)}"
            self.status_label.config(text=error_msg)
            self.update_progress(0, 0, error_msg)
            messagebox.showerror("错误", error_msg)
        except Exception as e:
            error_msg = f"错误: {str(e)}"
            self.status_label.config(text=error_msg)
            self.update_progress(0, 0, error_msg)
            messagebox.showerror("错误", error_msg)
        finally:
            self.progress.stop()
            self.progress.config(mode='determinate')
            self.crawl_btn.config(state=tk.NORMAL)
            self.filter_btn.config(state=tk.NORMAL)
            self.download_btn.config(state=tk.NORMAL)
            self.current_task = None
    
    def update_progress(self, current, total, message=""):
        if total > 0:
            percent = (current / total) * 100
            self.progress.config(value=percent)
            self.progress_percent.config(text=f"{percent:.0f}%")
        else:
            self.progress.config(value=0)
            self.progress_percent.config(text="")
        
        if message:
            self.progress_label.config(text=message)
            self.root.update()
    
    def update_image_list(self):
        for item in self.tree.get_children():
            self.tree.delete(item)
        
        display_images = self.filtered_images if self.filtered_images else self.images
        total_count = len(display_images)
        
        if self.filtered_images and len(self.filtered_images) != len(self.images):
            self.result_frame.config(text=f"提取的图片链接 (筛选后: {len(self.filtered_images)} 张, 总共: {len(self.images)} 张)")
        else:
            self.result_frame.config(text=f"提取的图片链接 (共 {total_count} 张)")
        
        for idx, img_url in enumerate(display_images, 1):
            display_url = img_url if len(img_url) < 100 else img_url[:100] + "..."
            is_selected = idx in self.selected_indices
            select_text = "☑" if is_selected else "☐"
            self.tree.insert('', tk.END, iid=str(idx), values=(select_text, idx, img_url))
        
        self.update_selected_count()
    
    def update_selected_count(self):
        count = len(self.selected_indices)
        self.selected_count_label.config(text=f"已选择: {count} 张")
    
    def on_tree_click(self, event):
        region = self.tree.identify('region', event.x, event.y)
        if region == 'cell':
            column = self.tree.identify_column(event.x)
            row_id = self.tree.identify_row(event.y)
            
            if column == '#1' and row_id:
                item_values = self.tree.item(row_id, 'values')
                if item_values:
                    idx = int(item_values[1])
                    self.toggle_selection(idx)
    
    def toggle_selection(self, idx):
        if idx in self.selected_indices:
            self.selected_indices.remove(idx)
        else:
            self.selected_indices.add(idx)
        
        self.update_select_all_state()
        self.update_image_list()
    
    def on_select_all_toggle(self):
        is_selected = self.select_all_var.get()
        display_images = self.filtered_images if self.filtered_images else self.images
        
        if is_selected:
            self.selected_indices = set(range(1, len(display_images) + 1))
        else:
            self.selected_indices = set()
        
        self.is_all_selected = is_selected
        self.update_image_list()
    
    def update_select_all_state(self):
        display_images = self.filtered_images if self.filtered_images else self.images
        total_count = len(display_images)
        
        if len(self.selected_indices) == total_count and total_count > 0:
            self.is_all_selected = True
            self.select_all_var.set(True)
        else:
            self.is_all_selected = False
            self.select_all_var.set(False)
    
    def on_tree_double_click(self, event):
        selected_item = self.tree.selection()
        if selected_item:
            item = self.tree.item(selected_item[0])
            img_url = item['values'][2]
            ImagePreviewWindow(self.root, img_url, self.base_url)
    
    def preview_selected(self):
        if not self.selected_indices:
            messagebox.showwarning("提示", "请先选择要预览的图片")
            return
        
        display_images = self.filtered_images if self.filtered_images else self.images
        for idx in sorted(self.selected_indices):
            if 0 < idx <= len(display_images):
                img_url = display_images[idx - 1]
                ImagePreviewWindow(self.root, img_url, self.base_url)
    
    def copy_selected_urls(self):
        if not self.selected_indices:
            messagebox.showwarning("提示", "请先选择要复制链接的图片")
            return
        
        display_images = self.filtered_images if self.filtered_images else self.images
        urls = []
        for idx in sorted(self.selected_indices):
            if 0 < idx <= len(display_images):
                urls.append(display_images[idx - 1])
        
        clipboard_text = "\n".join(urls)
        self.root.clipboard_clear()
        self.root.clipboard_append(clipboard_text)
        messagebox.showinfo("提示", f"已复制 {len(urls)} 个链接到剪贴板")
    
    def apply_filter(self):
        keyword = self.filter_entry.get().strip().lower()
        if not keyword:
            messagebox.showwarning("提示", "请输入筛选关键词")
            return
        
        if not self.images:
            messagebox.showwarning("提示", "没有可筛选的图片链接")
            return
        
        mode = self.filter_mode.get()
        filtered = []
        
        for img_url in self.images:
            contains_keyword = keyword in img_url.lower()
            if mode == "include" and contains_keyword:
                filtered.append(img_url)
            elif mode == "exclude" and not contains_keyword:
                filtered.append(img_url)
        
        self.filtered_images = filtered
        self.selected_indices = set()
        self.is_all_selected = False
        self.select_all_var.set(False)
        
        self.update_image_list()
        
        if mode == "include":
            self.status_label.config(text=f"筛选完成：包含 '{keyword}' 的图片共 {len(filtered)} 张")
        else:
            self.status_label.config(text=f"筛选完成：排除 '{keyword}' 的图片共 {len(filtered)} 张")
    
    def clear_filter(self):
        self.filter_entry.delete(0, tk.END)
        self.filtered_images = []
        self.selected_indices = set()
        self.is_all_selected = False
        self.select_all_var.set(False)
        
        self.update_image_list()
        self.status_label.config(text="筛选已清除")
    
    def get_full_url(self, img_url):
        parsed = urlparse(img_url)
        if parsed.scheme:
            return img_url
        return urljoin(self.base_url, img_url)
    
    def get_file_extension(self, url):
        parsed = urlparse(url)
        path = parsed.path.lower()
        if path.endswith('.png'):
            return '.png'
        elif path.endswith('.jpg') or path.endswith('.jpeg'):
            return '.jpg'
        elif path.endswith('.gif'):
            return '.gif'
        elif path.endswith('.bmp'):
            return '.bmp'
        elif path.endswith('.webp'):
            return '.webp'
        else:
            return '.jpg'
    
    def sanitize_filename(self, name):
        invalid_chars = '<>:"/\\|?*'
        for char in invalid_chars:
            name = name.replace(char, '_')
        return name[:50]
    
    def start_download(self):
        if not self.selected_indices:
            messagebox.showwarning("提示", "请先选择要下载的图片")
            return
        
        display_images = self.filtered_images if self.filtered_images else self.images
        selected_urls = []
        for idx in sorted(self.selected_indices):
            if 0 < idx <= len(display_images):
                selected_urls.append(display_images[idx - 1])
        
        if not selected_urls:
            messagebox.showwarning("提示", "没有有效的图片链接")
            return
        
        save_path = filedialog.askdirectory(title="选择保存文件夹")
        if not save_path:
            return
        
        self.download_total = len(selected_urls)
        self.download_success = 0
        self.download_failed = 0
        self.downloading = True
        self.current_task = 'download'
        
        self.download_btn.config(state=tk.DISABLED)
        self.crawl_btn.config(state=tk.DISABLED)
        self.filter_btn.config(state=tk.DISABLED)
        
        self.progress.config(value=0)
        self.update_progress(0, self.download_total, f"准备下载 {self.download_total} 张图片...")
        
        self.download_queue = Queue()
        for idx, url in enumerate(selected_urls, 1):
            self.download_queue.put((idx, url, save_path))
        
        self.download_thread = threading.Thread(target=self.download_worker, daemon=True)
        self.download_thread.start()
        
        self.check_download_progress()
    
    def download_worker(self):
        max_workers = min(5, self.download_total)
        
        def download_single(task):
            idx, url, save_path = task
            full_url = self.get_full_url(url)
            
            try:
                headers = {
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
                    'Accept': 'image/webp,image/apng,image/*,*/*;q=0.8',
                    'Referer': self.base_url
                }
                req = request.Request(full_url, headers=headers)
                
                with request.urlopen(req, timeout=30) as response:
                    image_data = response.read()
                
                ext = self.get_file_extension(full_url)
                filename_base = self.sanitize_filename(os.path.basename(urlparse(full_url).path))
                if not filename_base or filename_base == '/':
                    filename_base = f'image_{idx}'
                
                filename = filename_base + ext
                filepath = os.path.join(save_path, filename)
                
                counter = 1
                while os.path.exists(filepath):
                    name, e = os.path.splitext(filename_base)
                    filename = f"{name}_{counter}{ext}"
                    filepath = os.path.join(save_path, filename)
                    counter += 1
                
                with open(filepath, 'wb') as f:
                    f.write(image_data)
                
                return (idx, True, url, filepath, None)
                
            except Exception as e:
                return (idx, False, url, None, str(e))
        
        all_tasks = []
        while not self.download_queue.empty():
            all_tasks.append(self.download_queue.get())
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_task = {executor.submit(download_single, task): task for task in all_tasks}
            
            for future in as_completed(future_to_task):
                if not self.downloading:
                    break
                
                try:
                    result = future.result()
                    idx, success, url, filepath, error_msg = result
                    
                    if success:
                        self.download_success += 1
                    else:
                        self.download_failed += 1
                    
                except Exception as e:
                    self.download_failed += 1
        
        self.downloading = False
    
    def check_download_progress(self):
        if self.downloading:
            current = self.download_success + self.download_failed
            self.update_progress(
                current, 
                self.download_total, 
                f"正在下载: {current}/{self.download_total} (成功: {self.download_success}, 失败: {self.download_failed})"
            )
            self.root.after(100, self.check_download_progress)
        else:
            self.update_progress(
                self.download_total, 
                self.download_total, 
                f"下载完成: 成功 {self.download_success} 张, 失败 {self.download_failed} 张"
            )
            self.status_label.config(
                text=f"下载完成: 成功 {self.download_success} 张, 失败 {self.download_failed} 张"
            )
            
            self.download_btn.config(state=tk.NORMAL)
            self.crawl_btn.config(state=tk.NORMAL)
            self.filter_btn.config(state=tk.NORMAL)
            self.current_task = None
            
            if self.download_failed == 0:
                messagebox.showinfo("完成", f"所有图片下载完成！共下载 {self.download_success} 张")
            else:
                messagebox.showwarning("部分完成", f"下载完成！成功 {self.download_success} 张，失败 {self.download_failed} 张")
    
    def highlight_image_links(self):
        self.source_text.tag_remove('img_tag', '1.0', tk.END)
        self.source_text.tag_remove('img_url', '1.0', tk.END)
        self.source_text.tag_remove('img_attr', '1.0', tk.END)
        
        img_pattern = re.compile(r'<img[^>]*>', re.IGNORECASE)
        content = self.source_text.get('1.0', tk.END)
        
        for match in img_pattern.finditer(content):
            tag_start = match.start()
            tag_end = match.end()
            img_tag = match.group()
            
            start_pos = self._index_to_position(tag_start)
            end_pos = self._index_to_position(tag_end)
            
            self.source_text.tag_add('img_tag', start_pos, end_pos)
            
            src_pattern = re.compile(r'(src|data-src|data-original)\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)
            for src_match in src_pattern.finditer(img_tag):
                attr_name = src_match.group(1)
                attr_value = src_match.group(2)
                
                attr_start = tag_start + src_match.start(1)
                attr_end = tag_start + src_match.end(1)
                attr_start_pos = self._index_to_position(attr_start)
                attr_end_pos = self._index_to_position(attr_end)
                self.source_text.tag_add('img_attr', attr_start_pos, attr_end_pos)
                
                url_start = tag_start + src_match.start(2)
                url_end = tag_start + src_match.end(2)
                url_start_pos = self._index_to_position(url_start)
                url_end_pos = self._index_to_position(url_end)
                self.source_text.tag_add('img_url', url_start_pos, url_end_pos)
    
    def _index_to_position(self, char_index):
        content = self.source_text.get('1.0', tk.END)
        lines = content[:char_index].split('\n')
        line_num = len(lines)
        col_num = len(lines[-1])
        return f"{line_num}.{col_num}"
    
    def clear_all(self):
        self.url_entry.delete(0, tk.END)
        self.filter_entry.delete(0, tk.END)
        self.source_text.config(state=tk.NORMAL)
        self.source_text.delete(1.0, tk.END)
        self.source_text.config(state=tk.DISABLED)
        
        for item in self.tree.get_children():
            self.tree.delete(item)
        
        self.result_frame.config(text="提取的图片链接 (共 0 张)")
        self.status_label.config(text="就绪")
        self.progress_label.config(text="就绪")
        self.progress.config(value=0)
        self.progress_percent.config(text="0%")
        
        self.images = []
        self.filtered_images = []
        self.selected_indices = set()
        self.is_all_selected = False
        self.select_all_var.set(False)
        self.base_url = ""
        self.update_selected_count()

def cleanup():
    GDIPlusImageLoader.shutdown()
    ImagePreviewWindow.cleanup_temp_dir()

def main():
    atexit.register(cleanup)
    root = tk.Tk()
    app = ImageCrawlerApp(root)
    root.mainloop()

if __name__ == "__main__":
    main()

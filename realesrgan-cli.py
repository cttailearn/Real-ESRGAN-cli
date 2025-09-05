#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RealESRGAN 命令行工具
支持递归目录搜索、覆盖原图片保存、多并发处理等功能
"""

import os
import sys
import argparse
import subprocess
import platform
import shutil
import time
import json
from datetime import datetime
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Optional, Dict, Any
import threading

# 检查操作系统类型
IS_WINDOWS = platform.system() == 'Windows'
EXE_EXTENSION = '.exe' if IS_WINDOWS else ''

# 内置可执行文件路径
BUILTIN_REALESRGAN_PATH = "realesrgan-ncnn-vulkan.exe"

# 支持的图像格式
SUPPORTED_FORMATS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.tiff', '.tif'}

# 配置文件路径
CONFIG_FILE = "cli_config.json"

class Config:
    """配置管理类"""
    def __init__(self):
        self.realesrgan_path = ""
        self.default_model = "realesr-animevideov3"
        self.default_scale = 4
        self.default_format = "png"
        self.max_workers = 4
        self.overwrite_original = False
        self.recursive = True
        self.tta_mode = False
        self.tile_size = 0  # 0表示自动，>=32为手动设置
        self.load_config()
    
    def load_config(self):
        """加载配置文件"""
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    for key, value in data.items():
                        if hasattr(self, key):
                            setattr(self, key, value)
            except Exception as e:
                print(f"警告: 加载配置文件失败: {e}")
    
    def save_config(self):
        """保存配置文件"""
        try:
            data = {
                'realesrgan_path': self.realesrgan_path,
                'default_model': self.default_model,
                'default_scale': self.default_scale,
                'default_format': self.default_format,
                'max_workers': self.max_workers,
                'overwrite_original': self.overwrite_original,
                'recursive': self.recursive,
                'tta_mode': self.tta_mode,
                'tile_size': self.tile_size
            }
            with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"警告: 保存配置文件失败: {e}")

class RealESRGANCLI:
    """RealESRGAN 命令行工具主类"""
    
    def __init__(self):
        self.config = Config()
        self.lock = threading.Lock()
        self.processed_count = 0
        self.failed_count = 0
        self.start_time = None
    
    def get_realesrgan_path(self) -> Optional[str]:
        """按优先级获取RealESRGAN可执行文件路径"""
        # 1. 检查环境变量
        env_path = os.environ.get('REALESRGAN_PATH')
        if env_path and os.path.isfile(env_path):
            return env_path
        
        # 2. 检查系统PATH中的可执行文件
        system_path = shutil.which(f'realesrgan-ncnn-vulkan{EXE_EXTENSION}')
        if system_path:
            return system_path
        
        # 3. 检查用户设置的路径
        if self.config.realesrgan_path and os.path.isfile(self.config.realesrgan_path):
            return self.config.realesrgan_path
        
        # 4. 检查内置可执行文件路径
        if os.path.isfile(BUILTIN_REALESRGAN_PATH):
            return BUILTIN_REALESRGAN_PATH
        
        return None
    
    def find_images(self, directory: str, recursive: bool = True) -> List[str]:
        """递归查找目录中的图像文件"""
        images = []
        directory = Path(directory)
        
        if not directory.exists():
            print(f"错误: 目录不存在: {directory}")
            return images
        
        if recursive:
            # 递归搜索
            for file_path in directory.rglob('*'):
                if file_path.is_file() and file_path.suffix.lower() in SUPPORTED_FORMATS:
                    images.append(str(file_path))
        else:
            # 只搜索当前目录
            for file_path in directory.iterdir():
                if file_path.is_file() and file_path.suffix.lower() in SUPPORTED_FORMATS:
                    images.append(str(file_path))
        
        return sorted(images)
    
    def get_output_path(self, input_path: str, output_dir: Optional[str] = None, 
                       overwrite: bool = False, output_format: str = "png") -> str:
        """生成输出文件路径"""
        input_path = Path(input_path)
        
        if overwrite:
            # 覆盖原文件
            return str(input_path)
        
        if output_dir:
            # 指定输出目录
            output_dir = Path(output_dir)
            output_dir.mkdir(parents=True, exist_ok=True)
            
            # 保持相对目录结构
            relative_path = input_path.relative_to(input_path.parents[-2] if len(input_path.parents) > 1 else input_path.parent)
            output_path = output_dir / relative_path.with_suffix(f'.{output_format}')
            output_path.parent.mkdir(parents=True, exist_ok=True)
            return str(output_path)
        else:
            # 在原目录生成新文件
            stem = input_path.stem
            parent = input_path.parent
            return str(parent / f"{stem}_enhanced.{output_format}")
    
    def process_single_image(self, input_path: str, output_path: str, 
                           model: str, scale: int, tta: bool = False, tile_size: int = 0) -> bool:
        """处理单张图像"""
        realesrgan_path = self.get_realesrgan_path()
        if not realesrgan_path:
            print(f"错误: 找不到 RealESRGAN 可执行文件")
            return False
        
        # 构建命令
        command = [
            realesrgan_path,
            "-i", input_path,
            "-o", output_path,
            "-n", model,
            "-s", str(scale)
        ]
        
        # 添加tile-size参数（当tile_size > 0时）
        if tile_size > 0:
            command.extend(["-t", str(tile_size)])
        
        if tta:
            command.append("-x")
        
        try:
            # 执行命令
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                shell=IS_WINDOWS
            )
            
            if result.returncode == 0:
                with self.lock:
                    self.processed_count += 1
                print(f"✓ 处理完成: {input_path} -> {output_path}")
                return True
            else:
                with self.lock:
                    self.failed_count += 1
                print(f"✗ 处理失败: {input_path}")
                if result.stderr:
                    print(f"  错误信息: {result.stderr.strip()}")
                return False
                
        except Exception as e:
            with self.lock:
                self.failed_count += 1
            print(f"✗ 处理异常: {input_path} - {str(e)}")
            return False
    
    def process_images_batch(self, images: List[str], output_dir: Optional[str] = None,
                           model: str = "realesr-animevideov3", scale: int = 4,
                           output_format: str = "png", overwrite: bool = False,
                           tta: bool = False, max_workers: int = 4, tile_size: int = 0) -> Dict[str, Any]:
        """批量处理图像"""
        if not images:
            print("没有找到需要处理的图像文件")
            return {"processed": 0, "failed": 0, "duration": 0}
        
        print(f"找到 {len(images)} 个图像文件")
        print(f"使用模型: {model}")
        print(f"缩放比例: {scale}x")
        print(f"输出格式: {output_format}")
        print(f"并发数: {max_workers}")
        print(f"覆盖原文件: {'是' if overwrite else '否'}")
        print(f"TTA模式: {'是' if tta else '否'}")
        print(f"Tile大小: {'自动' if tile_size == 0 else str(tile_size)}")
        print("-" * 50)
        
        self.start_time = time.time()
        self.processed_count = 0
        self.failed_count = 0
        
        # 使用线程池并发处理
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            # 提交所有任务
            future_to_image = {}
            for image_path in images:
                output_path = self.get_output_path(
                    image_path, output_dir, overwrite, output_format
                )
                future = executor.submit(
                    self.process_single_image, image_path, output_path, 
                    model, scale, tta, tile_size
                )
                future_to_image[future] = image_path
            
            # 等待所有任务完成
            for future in as_completed(future_to_image):
                image_path = future_to_image[future]
                try:
                    future.result()
                except Exception as e:
                    print(f"✗ 任务异常: {image_path} - {str(e)}")
                    with self.lock:
                        self.failed_count += 1
        
        duration = time.time() - self.start_time
        
        print("-" * 50)
        print(f"处理完成!")
        print(f"成功: {self.processed_count} 个")
        print(f"失败: {self.failed_count} 个")
        print(f"总耗时: {self.format_duration(duration)}")
        
        return {
            "processed": self.processed_count,
            "failed": self.failed_count,
            "duration": duration
        }
    
    def format_duration(self, seconds: float) -> str:
        """格式化时长显示"""
        if seconds < 60:
            return f"{seconds:.2f} 秒"
        elif seconds < 3600:
            minutes = int(seconds // 60)
            secs = seconds % 60
            return f"{minutes} 分 {secs:.2f} 秒"
        else:
            hours = int(seconds // 3600)
            minutes = int((seconds % 3600) // 60)
            secs = seconds % 60
            return f"{hours} 小时 {minutes} 分 {secs:.2f} 秒"

def main():
    parser = argparse.ArgumentParser(
        description="RealESRGAN 命令行工具 - 支持递归目录搜索、多并发处理",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例用法:
  %(prog)s -i /path/to/images -r                    # 递归处理目录中的所有图像
  %(prog)s -i /path/to/images -o /path/to/output    # 指定输出目录
  %(prog)s -i /path/to/images --overwrite           # 覆盖原图像文件
  %(prog)s -i /path/to/images -j 8                  # 使用8个并发线程
  %(prog)s -i /path/to/images -m realesrgan-x4plus  # 使用指定模型
  %(prog)s --config                                 # 显示当前配置
  %(prog)s --set-config realesrgan_path /path/to/exe # 设置配置项
        """
    )
    
    # 基本参数
    parser.add_argument('-i', '--input', type=str, help='输入图像文件或目录路径')
    parser.add_argument('-o', '--output', type=str, help='输出目录路径（可选）')
    parser.add_argument('-r', '--recursive', action='store_true', 
                       help='递归搜索子目录中的图像文件')
    parser.add_argument('--overwrite', action='store_true', 
                       help='覆盖原图像文件（保持原文件名和位置）')
    
    # 处理参数
    parser.add_argument('-m', '--model', type=str, 
                       choices=['realesr-animevideov3', 'realesrgan-x4plus', 'realesrgan-x4plus-anime'],
                       help='使用的模型名称')
    parser.add_argument('-s', '--scale', type=int, choices=[2, 3, 4], 
                       help='缩放比例')
    parser.add_argument('-f', '--format', type=str, 
                       choices=['jpg', 'png', 'webp'],
                       help='输出图像格式')
    parser.add_argument('-x', '--tta', action='store_true', 
                       help='启用TTA模式（提高质量但速度较慢）')
    parser.add_argument('-t', '--tile-size', type=int, 
                       help='Tile大小（>=32或0=自动，默认=0）用于处理大图像')
    
    # 并发参数
    parser.add_argument('-j', '--jobs', type=int, 
                       help='并发处理的线程数')
    
    # 配置管理
    parser.add_argument('--config', action='store_true', 
                       help='显示当前配置')
    parser.add_argument('--set-config', nargs=2, metavar=('KEY', 'VALUE'),
                       help='设置配置项，例如: --set-config realesrgan_path /path/to/exe')
    
    args = parser.parse_args()
    
    cli = RealESRGANCLI()
    
    # 处理配置相关命令
    if args.config:
        print("当前配置:")
        print(f"  RealESRGAN路径: {cli.config.realesrgan_path or '自动检测'}")
        print(f"  默认模型: {cli.config.default_model}")
        print(f"  默认缩放: {cli.config.default_scale}x")
        print(f"  默认格式: {cli.config.default_format}")
        print(f"  最大并发: {cli.config.max_workers}")
        print(f"  覆盖原文件: {cli.config.overwrite_original}")
        print(f"  递归搜索: {cli.config.recursive}")
        print(f"  TTA模式: {cli.config.tta_mode}")
        print(f"  Tile大小: {'自动' if cli.config.tile_size == 0 else str(cli.config.tile_size)}")
        return
    
    if args.set_config:
        key, value = args.set_config
        if hasattr(cli.config, key):
            # 类型转换
            if key in ['default_scale', 'max_workers', 'tile_size']:
                value = int(value)
            elif key in ['overwrite_original', 'recursive', 'tta_mode']:
                value = value.lower() in ['true', '1', 'yes', 'on']
            
            setattr(cli.config, key, value)
            cli.config.save_config()
            print(f"配置已更新: {key} = {value}")
        else:
            print(f"错误: 未知的配置项 '{key}'")
        return
    
    # 检查必需参数
    if not args.input:
        parser.error("必须指定输入路径 (-i/--input)")
    
    # 检查RealESRGAN可执行文件
    realesrgan_path = cli.get_realesrgan_path()
    if not realesrgan_path:
        print("错误: 找不到 RealESRGAN 可执行文件")
        print("请确保:")
        print("1. realesrgan-ncnn-vulkan.exe 在当前目录")
        print("2. 或者在系统 PATH 中")
        print("3. 或者设置 REALESRGAN_PATH 环境变量")
        print("4. 或者使用 --set-config 设置路径")
        sys.exit(1)
    
    print(f"使用 RealESRGAN: {realesrgan_path}")
    
    # 获取参数值（优先使用命令行参数，否则使用配置文件默认值）
    model = args.model or cli.config.default_model
    scale = args.scale or cli.config.default_scale
    output_format = args.format or cli.config.default_format
    max_workers = args.jobs or cli.config.max_workers
    recursive = args.recursive if args.recursive else cli.config.recursive
    overwrite = args.overwrite if args.overwrite else cli.config.overwrite_original
    tta = args.tta if args.tta else cli.config.tta_mode
    tile_size = getattr(args, 'tile_size', None) or cli.config.tile_size
    
    # 处理输入路径
    input_path = Path(args.input)
    
    if input_path.is_file():
        # 单个文件
        if input_path.suffix.lower() not in SUPPORTED_FORMATS:
            print(f"错误: 不支持的文件格式: {input_path.suffix}")
            sys.exit(1)
        
        images = [str(input_path)]
    elif input_path.is_dir():
        # 目录
        images = cli.find_images(str(input_path), recursive)
    else:
        print(f"错误: 输入路径不存在: {input_path}")
        sys.exit(1)
    
    if not images:
        print("没有找到支持的图像文件")
        sys.exit(1)
    
    # 开始批量处理
    result = cli.process_images_batch(
        images=images,
        output_dir=args.output,
        model=model,
        scale=scale,
        output_format=output_format,
        overwrite=overwrite,
        tta=tta,
        max_workers=max_workers,
        tile_size=tile_size
    )
    
    # 根据结果设置退出码
    if result['failed'] > 0:
        sys.exit(1)

if __name__ == "__main__":
    main()

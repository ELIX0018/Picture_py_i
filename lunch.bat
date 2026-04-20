@echo off
chcp 65001 >nul
title 网络图片提取器
py image_crawler.py
if errorlevel 1 (
    echo.
    echo 程序启动失败，请检查Python是否正确安装
    echo 请确保已安装Python并添加到系统PATH
    pause
)

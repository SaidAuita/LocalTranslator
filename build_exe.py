import os
import sys
import shutil
import subprocess
import zipfile


def safe_remove_junction_or_dir(path: str):
    """Safely remove NTFS junction before deleting build/dist folders so real models are NEVER touched."""
    if not os.path.exists(path) and not os.path.islink(path):
        return
    models_junc = os.path.join(path, "models")
    if os.path.exists(models_junc) or os.path.islink(models_junc):
        # 'rmdir' on Windows removes a directory junction without touching target files
        subprocess.call(["cmd", "/c", "rmdir", models_junc], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    shutil.rmtree(path, ignore_errors=True)


def pack_portable_zip(base_dir: str, dist_dir: str, app_version: str) -> str:
    """Create clean portable ZIP archive (excluding personal config.json and models folder)."""
    zip_name = f"LocalTranslator-v{app_version}-windows-x64.zip"
    zip_path = os.path.join(base_dir, zip_name)
    print(f"Упаковка портативного архива {zip_name}...")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, dirs, files in os.walk(dist_dir):
            if "models" in dirs:
                dirs.remove("models")
            is_top = os.path.abspath(root) == os.path.abspath(dist_dir)
            for file in files:
                if is_top and file.lower() == "config.json":
                    continue
                full_path = os.path.join(root, file)
                if os.path.islink(full_path):
                    continue
                rel_path = os.path.relpath(full_path, os.path.dirname(dist_dir))
                zf.write(full_path, rel_path)
        zf.writestr("LocalTranslator/portable.flag", "portable\n")

    zip_mb = os.path.getsize(zip_path) / (1024 * 1024)
    print(f"  [OK] Портативный архив создан: {zip_path} ({zip_mb:.1f} МБ)")
    return zip_path


def main():
    from app.config import APP_VERSION

    local_only = "--local-only" in sys.argv
    portable_only = "--portable-only" in sys.argv
    pack_only = "--pack-only" in sys.argv  # Fast-pack existing dist/LocalTranslator into Portable ZIP

    if pack_only:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        dist_dir = os.path.join(base_dir, "dist", "LocalTranslator")
        if not os.path.isfile(os.path.join(dist_dir, "LocalTranslator.exe")):
            print("[!] dist/LocalTranslator/LocalTranslator.exe не найден, запускаю полную сборку...")
            pack_only = False
        else:
            zip_path = pack_portable_zip(base_dir, dist_dir, APP_VERSION)
            print(f"\nГотово: {zip_path}")
            return

    if local_only:
        mode_lbl = "(только локальный dist/LocalTranslator)"
    elif portable_only:
        mode_lbl = "(локальный EXE + Portable ZIP)"
    else:
        mode_lbl = "(.EXE + Portable ZIP + Setup)"

    print("=" * 64)
    print(f"  Сборка Local Translator v{APP_VERSION} {mode_lbl}")
    print("=" * 64)
    print()

    base_dir = os.path.dirname(os.path.abspath(__file__))
    os.chdir(base_dir)

    # Terminate any running instance of LocalTranslator.exe so files aren't locked
    subprocess.call(["taskkill", "/F", "/IM", "LocalTranslator.exe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # 1. Clean previous dist safely (keep build/ cache in --local-only / --portable-only for fast rebuilds!)
    print("[1/3] Безопасная подготовка папки сборки...")
    build_dir = os.path.join(base_dir, "build")
    dist_dir = os.path.join(base_dir, "dist", "LocalTranslator")
    if not local_only and not portable_only:
        safe_remove_junction_or_dir(build_dir)
    safe_remove_junction_or_dir(dist_dir)

    # 2. Run PyInstaller into staging distpath so an open Explorer window in dist/LocalTranslator never causes WinError 32!
    print("[2/3] Сборка автономного приложения PyInstaller...")
    stage_dist_root = os.path.join(base_dir, "build", "stage_dist")
    shutil.rmtree(stage_dist_root, ignore_errors=True)
    spec_file = os.path.join(base_dir, "build_app.spec")
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--distpath", stage_dist_root]
    if not local_only and not portable_only:
        cmd.append("--clean")
    cmd.append(spec_file)
    ret = subprocess.call(cmd)
    if ret != 0:
        print(f"\n[ОШИБКА] Сборка PyInstaller завершилась с кодом: {ret}")
        sys.exit(ret)

    staged_app_dir = os.path.join(stage_dist_root, "LocalTranslator")
    os.makedirs(dist_dir, exist_ok=True)
    for item in os.listdir(staged_app_dir):
        s_item = os.path.join(staged_app_dir, item)
        d_item = os.path.join(dist_dir, item)
        if os.path.isdir(s_item):
            shutil.rmtree(d_item, ignore_errors=True)
            shutil.copytree(s_item, d_item, dirs_exist_ok=True)
        else:
            shutil.copy2(s_item, d_item)
    shutil.rmtree(stage_dist_root, ignore_errors=True)

    # 3. Copy resources
    print("[3/3] Копирование графических ресурсов...")
    src_images = os.path.join(base_dir, "images")
    dst_images = os.path.join(dist_dir, "images")
    if os.path.exists(src_images):
        if os.path.exists(dst_images):
            shutil.rmtree(dst_images)
        shutil.copytree(src_images, dst_images)

    zip_path = ""
    setup_out_exe = ""

    if not local_only:
        # 4. Create clean Portable ZIP archive
        print("[4/5] Сборка Portable ZIP...")
        zip_path = pack_portable_zip(base_dir, dist_dir, APP_VERSION)

    if not local_only and not portable_only:
        # 5. Build Graphical Windows Setup Installer
        installer_dir = os.path.join(base_dir, "installer")
        payload_zip = os.path.join(installer_dir, "payload.zip")
        setup_out_exe = os.path.join(base_dir, "dist", f"LocalTranslator-Setup-v{APP_VERSION}.exe")

        if os.path.isdir(installer_dir) and shutil.which("dotnet"):
            print(f"[5/5] Сборка графического установщика LocalTranslator-Setup-v{APP_VERSION}.exe...")
            with zipfile.ZipFile(payload_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as pzf:
                for root, dirs, files in os.walk(dist_dir):
                    if "models" in dirs:
                        dirs.remove("models")
                    for file in files:
                        full_path = os.path.join(root, file)
                        rel_path = os.path.relpath(full_path, dist_dir)
                        pzf.write(full_path, rel_path)

            pub_dir = os.path.join(installer_dir, "publish")
            shutil.rmtree(pub_dir, ignore_errors=True)
            d_ret = subprocess.call([
                "dotnet", "publish",
                os.path.join(installer_dir, "Installer.csproj"),
                "-c", "Release",
                "-r", "win-x64",
                "--self-contained", "false",
                "-p:PublishSingleFile=true",
                "-o", pub_dir,
            ])
            try:
                os.remove(payload_zip)
            except OSError:
                pass

            built_setup = os.path.join(pub_dir, f"LocalTranslator-Setup-v{APP_VERSION}.exe")
            if d_ret == 0 and os.path.isfile(built_setup):
                shutil.copy2(built_setup, setup_out_exe)
                shutil.copy2(built_setup, os.path.join(base_dir, f"LocalTranslator-Setup-v{APP_VERSION}.exe"))
                shutil.rmtree(pub_dir, ignore_errors=True)
                setup_mb = os.path.getsize(setup_out_exe) / (1024 * 1024)
                print(f"  [OK] Установщик готов: {setup_out_exe} ({setup_mb:.1f} МБ)")
            else:
                print("  [!] Предупреждение: не удалось собрать Setup.exe через dotnet.")

    # Restore local dev convenience: config.json & models junction in dist/LocalTranslator
    src_cfg = os.path.join(base_dir, "config.json")
    if os.path.exists(src_cfg):
        shutil.copy2(src_cfg, os.path.join(dist_dir, "config.json"))

    models_src = os.path.join(base_dir, "models")
    models_dst = os.path.join(dist_dir, "models")
    if os.path.exists(models_src) and not os.path.exists(models_dst):
        subprocess.call(["cmd", "/c", "mklink", "/J", models_dst, models_src], stdout=subprocess.DEVNULL)

    print()
    print("=" * 64)
    print("  Сборка успешно завершена!")
    print(f"  • Приложение:  {os.path.join(dist_dir, 'LocalTranslator.exe')}")
    if not local_only:
        print(f"  • Установщик:  {setup_out_exe}")
        print(f"  • Portable:    {zip_path}")
    print("=" * 64)


if __name__ == "__main__":
    main()

"""A made-up hardware profile for screenshots and trying the app without reading the real PC."""

from pc_advisor.models import (
    BoardInfo,
    CpuInfo,
    GpuInfo,
    HardwareProfile,
    MemoryInfo,
    StorageInfo,
)


def demo_profile() -> HardwareProfile:
    return HardwareProfile(
        cpu=CpuInfo(model="AMD Ryzen 5 5600", cores=6, threads=12),
        gpus=[
            GpuInfo(
                vendor="NVIDIA",
                model="NVIDIA GeForce RTX 3060 12 GB",
                raw_model=None,
            )
        ],
        memory=MemoryInfo(total_gb=16.0, modules=2, speed_mhz=3000, channels=2),
        storage=[
            StorageInfo(model="Demo SATA SSD 480GB", size_gb=447.1, kind="ssd"),
            StorageInfo(model="Demo HDD 1TB", size_gb=931.5, kind="hdd"),
        ],
        board=BoardInfo(vendor="ASRock", model="ASRock B450M-HDV R4.0", socket="AM4"),
        missing=[],
    )

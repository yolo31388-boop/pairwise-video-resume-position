# pairwise-video-resume-position

## 领域

应用开发

## 主题

视频记忆播放位置

## 说明

进度按周期、多端按时间戳、片尾按阈值。

## 目录

- `mobile/__init__.py`
- `mobile/videoresume.py`：15 个待实现函数，当前全部抛出 `NotImplementedError`
- `tests/test_videoresume.py`：15 个参数化用例
- `conftest.py`：把仓库根目录加入 `sys.path`

## 运行

```bash
python -m pytest -q
```

初始状态：15 个用例全部失败。

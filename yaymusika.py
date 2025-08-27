import asyncio
import configparser
import sys
import traceback
import os
from typing import List, Tuple

import mpv
import urwid
from yandex_music import Client
from yandex_music.exceptions import UnauthorizedError

try:
    from mpris_server.adapters import MprisAdapter, PlayState
    from mpris_server.server import Server
except ImportError:
    Server = None
    MprisAdapter = None
    PlayState = None

# Ensure stderr uses UTF-8 encoding
if sys.stderr.encoding != "utf-8":
    try:
        sys.stderr.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

# Загрузка конфигурации из config.ini
config = configparser.ConfigParser()
try:
    config.read("config.ini")
    if "YandexMusic" not in config:
        config["YandexMusic"] = {}
    YANDEX_TOKEN = config["YandexMusic"].get("Token", None)
    AUTO_PLAY = config["YandexMusic"].getboolean("AutoPlay", False)
    AUTO_WAVE = config["YandexMusic"].getboolean("AutoWave", False)
    THEME = config["YandexMusic"].get("Theme", "dark")
    LOOP_MODE = config["YandexMusic"].get("LoopMode", "off")
except (KeyError, FileNotFoundError) as e:
    print(f"Ошибка загрузки конфигурации из config.ini: {e}", file=sys.stderr)
    YANDEX_TOKEN = None
    AUTO_PLAY = False
    AUTO_WAVE = False
    THEME = "dark"
    LOOP_MODE = "off"

# Сохранение конфигурации
def save_config(token=None, auto_play=None, auto_wave=None, theme=None, loop_mode=None):
    """Сохранение настроек в config.ini"""
    config = configparser.ConfigParser()
    config.read("config.ini")
    if "YandexMusic" not in config:
        config["YandexMusic"] = {}
    if token is not None:
        config["YandexMusic"]["Token"] = token
    if auto_play is not None:
        config["YandexMusic"]["AutoPlay"] = str(auto_play)
    if auto_wave is not None:
        config["YandexMusic"]["AutoWave"] = str(auto_wave)
    if theme is not None:
        config["YandexMusic"]["Theme"] = theme
    if loop_mode is not None:
        config["YandexMusic"]["LoopMode"] = loop_mode
    with open("config.ini", "w", encoding="utf-8") as configfile:
        config.write(configfile)

# Палитры для тем
PALETTES = {
    "dark": [
        ("default", "white", "black", "standout"),
        ("header", "white", "dark blue", "bold"),
        ("highlight", "black", "light cyan", "standout"),
        ("playing", "yellow", "black", "bold"),
        ("error", "white", "dark red", "bold"),
        ("controls", "light gray", "black"),
        ("notification", "white", "dark magenta", "bold"),
        ("search", "white", "dark green", "bold"),
        ("focus", "black", "light gray", "standout"),
    ],
    "light": [
        ("default", "black", "white", "standout"),
        ("header", "black", "light blue", "bold"),
        ("highlight", "white", "dark cyan", "standout"),
        ("playing", "dark magenta", "white", "bold"),
        ("error", "black", "light red", "bold"),
        ("controls", "dark gray", "white"),
        ("notification", "black", "light magenta", "bold"),
        ("search", "black", "light green", "bold"),
        ("focus", "white", "dark gray", "standout"),
    ],
    "transparent": [
        ("default", "white", "default", "standout"),
        ("header", "white", "dark blue", "bold"),
        ("highlight", "black", "light cyan", "standout"),
        ("playing", "yellow", "black", "bold"),
        ("error", "white", "dark red", "bold"),
        ("controls", "light gray", "black"),
        ("notification", "white", "dark magenta", "bold"),
        ("search", "white", "dark green", "bold"),
        ("focus", "black", "light gray", "standout"),
    ]
}

def format_time(seconds):
    """Форматирование времени в MM:SS"""
    if seconds is None:
        return "00:00"
    minutes = int(seconds // 60)
    seconds = int(seconds % 60)
    return f"{minutes:02d}:{seconds:02d}"

class MusicApp:
    def __init__(self):
        self.yandex_client = None
        self.player = mpv.MPV()
        self.queue: List[Tuple[str, str]] = []
        self.played_tracks: List[Tuple[str, str]] = []
        self.current_track = None
        self.is_playing = False
        self.library_tracks = []
        self.search_results = []
        self.search_query = ""
        self.mode = "library"  # Режимы: library, queue, search, settings
        self.library_focus = 0
        self.queue_focus = 0
        self.settings_focus = 0
        self.mpris_server = None
        self.main_loop = None
        self.my_wave_active = False
        self.station_id = "user:onyourwave"
        self.last_queue_id = None
        self.auto_play = AUTO_PLAY
        self.auto_wave = AUTO_WAVE
        self.theme = THEME
        self.loop_mode = LOOP_MODE if LOOP_MODE in ["off", "track", "queue"] else "off"
        self.token_changed = False
        self.wave_track_ids = set()  # Множество для отслеживания ID треков в "Моя волна"

        # UI элементы для основного экрана
        self.search_input = urwid.Edit(("header", "Поиск: "), multiline=False)
        self.notification = urwid.Text(("notification", ""), align="right")
        self.library_list = urwid.ListBox(
            urwid.SimpleFocusListWalker(
                [
                    urwid.AttrMap(
                        urwid.Text("Библиотека загружается...", wrap="clip"), "default"
                    )
                ]
            )
        )
        self.queue_list = urwid.ListBox(
            urwid.SimpleFocusListWalker(
                [urwid.AttrMap(urwid.Text("Очередь пуста", wrap="clip"), "default")]
            )
        )
        self.status = urwid.Text(("default", "Сейчас играет: Ничего"))
        self.controls = urwid.Text(
            (
                "controls",
                "/: поиск, Enter: добавить, p: пуск, n: след, b: пред, d: удалить, h: библиотека, w: волна, s: настройки, l: зацикливание, Tab: переключить, q: выход",
            )
        )

        # UI элементы для экрана настроек
        self.settings_token_input = urwid.Edit(
            ("header", "Yandex Music токен: "), 
            edit_text=YANDEX_TOKEN or ""
        )
        self.settings_auto_play = urwid.CheckBox(
            "Автопроигрывание", 
            state=self.auto_play
        )
        self.settings_auto_wave = urwid.CheckBox(
            "Автозапуск Моя волна", 
            state=self.auto_wave
        )
        self.settings_theme_group = []
        self.settings_theme_dark = urwid.RadioButton(
            self.settings_theme_group, "Тёмная", state=(self.theme == "dark")
        )
        self.settings_theme_light = urwid.RadioButton(
            self.settings_theme_group, "Светлая", state=(self.theme == "light")
        )
        self.settings_theme_transparent = urwid.RadioButton(
            self.settings_theme_group, "Прозрачная", state=(self.theme == "transparent")
        )
        self.settings_loop_group = []
        self.settings_loop_off = urwid.RadioButton(
            self.settings_loop_group, "Зацикливание выключено", state=(self.loop_mode == "off")
        )
        self.settings_loop_track = urwid.RadioButton(
            self.settings_loop_group, "Зацикливание трека", state=(self.loop_mode == "track")
        )
        self.settings_loop_queue = urwid.RadioButton(
            self.settings_loop_group, "Зацикливание очереди", state=(self.loop_mode == "queue")
        )
        self.settings_notification = urwid.Text(("notification", ""), align="center")
        self.settings_controls = urwid.Text(
            ("controls", "Enter: сохранить, Esc: отменить, up/down: выбор")
        )
        self.settings_list = urwid.ListBox(
            urwid.SimpleFocusListWalker([
                urwid.AttrMap(self.settings_token_input, "default"),
                urwid.AttrMap(self.settings_auto_play, "default"),
                urwid.AttrMap(self.settings_auto_wave, "default"),
                urwid.AttrMap(self.settings_theme_dark, "default"),
                urwid.AttrMap(self.settings_theme_light, "default"),
                urwid.AttrMap(self.settings_theme_transparent, "default"),
                urwid.AttrMap(self.settings_loop_off, "default"),
                urwid.AttrMap(self.settings_loop_track, "default"),
                urwid.AttrMap(self.settings_loop_queue, "default"),
                urwid.AttrMap(self.settings_notification, "default"),
                urwid.AttrMap(self.settings_controls, "default")
            ])
        )
        self.settings_widget = urwid.Frame(
            urwid.Padding(self.settings_list, align="center", width=("relative", 80)),
            header=urwid.Text(("header", "Настройки"), align="center"),
            footer=urwid.Text("")
        )

        # Макет основного экрана
        header = urwid.Columns(
            [("weight", 2, self.search_input), ("weight", 0.7, self.notification)]
        )
        body = urwid.Columns(
            [
                (
                    "weight",
                    2,
                    urwid.Frame(
                        self.library_list, header=urwid.Text(("header", "Библиотека"))
                    ),
                ),
                (
                    "weight",
                    0.7,
                    urwid.Frame(
                        self.queue_list, header=urwid.Text(("header", "Очередь"))
                    ),
                ),
            ]
        )
        footer = urwid.Pile([self.status, self.controls])
        self.main_widget = urwid.Frame(header=header, body=body, footer=footer)

        # Начальный виджет
        self.current_widget = self.main_widget

    def clear_notification(self, loop, _data):
        """Очистка уведомления через 3 секунды."""
        if self.mode == "settings":
            self.settings_notification.set_text(("notification", ""))
        else:
            self.notification.set_text(("notification", ""))
        if self.main_loop:
            try:
                self.main_loop.draw_screen()
            except Exception as e:
                print(f"Ошибка отрисовки экрана: {e}\n{traceback.format_exc()}", file=sys.stderr)

    def set_notification(self, text: str, style: str = "notification"):
        """Установить короткое уведомление с таймером очистки."""
        if len(text) > 40:
            text = text[:37] + "..."
        if self.mode == "settings":
            self.settings_notification.set_text((style, text))
        else:
            self.notification.set_text((style, text))
        if self.main_loop:
            try:
                self.main_loop.set_alarm_in(3.0, self.clear_notification)
                self.main_loop.draw_screen()
            except Exception as e:
                print(f"Ошибка установки уведомления: {e}\n{traceback.format_exc()}", file=sys.stderr)

    def get_selected_track(self):
        """Получить выбранный трек в библиотеке или поиске."""
        if self.mode == "library" and 0 <= self.library_focus < len(
            self.library_tracks
        ):
            return self.library_tracks[self.library_focus]
        elif self.mode == "search" and 0 <= self.library_focus < len(
            self.search_results
        ):
            return self.search_results[self.library_focus]
        return None

    def update_library(self):
        """Обновить список библиотеки или результатов поиска."""
        walker = urwid.SimpleFocusListWalker([])
        if self.mode == "search" and self.search_results:
            for i, (name, _) in enumerate(self.search_results):
                style = "search" if i == self.library_focus else "default"
                name = name[:40] if len(name) > 40 else name
                walker.append(urwid.AttrMap(urwid.Text(name, wrap="clip"), style))
        elif self.library_tracks:
            for i, (name, _) in enumerate(self.library_tracks):
                style = "highlight" if i == self.library_focus else "default"
                name = name[:40] if len(name) > 40 else name
                walker.append(urwid.AttrMap(urwid.Text(name, wrap="clip"), style))
        else:
            walker.append(
                urwid.AttrMap(urwid.Text("Библиотека пуста", wrap="clip"), "default")
            )
        self.library_list.body = walker
        if 0 <= self.library_focus < len(walker):
            self.library_list.set_focus(self.library_focus)
        else:
            self.library_focus = 0
            self.library_list.set_focus(0)
        if self.main_loop:
            try:
                self.main_loop.draw_screen()
            except Exception as e:
                print(f"Ошибка обновления библиотеки: {e}\n{traceback.format_exc()}", file=sys.stderr)

    def update_queue(self):
        """Обновить список очереди."""
        walker = urwid.SimpleFocusListWalker([])
        if self.queue:
            for i, (name, _) in enumerate(self.queue):
                style = "highlight" if i == self.queue_focus else "default"
                name = name[:30] if len(name) > 30 else name
                walker.append(urwid.AttrMap(urwid.Text(name, wrap="clip"), style))
        else:
            walker.append(
                urwid.AttrMap(urwid.Text("Очередь пуста", wrap="clip"), "default")
            )
        self.queue_list.body = walker
        if 0 <= self.queue_focus < len(walker):
            self.queue_list.set_focus(self.queue_focus)
        else:
            self.queue_focus = 0
            self.queue_list.set_focus(0)
        if self.main_loop:
            try:
                self.main_loop.draw_screen()
            except Exception as e:
                print(f"Ошибка обновления очереди: {e}\n{traceback.format_exc()}", file=sys.stderr)

    def update_status(self):
        """Обновить строку статуса с информацией о времени трека."""
        try:
            if self.current_track and self.is_playing:
                current_time = self.player.time_pos or 0
                duration = self.player.duration or 0
                time_str = f"{format_time(current_time)} / {format_time(duration)}"
                status_text = f"Сейчас играет: {self.current_track[0][:25]} [{time_str}] (Зацикливание: {self.loop_mode})"
                style = "playing"
            else:
                status_text = f"Сейчас играет: Ничего (Зацикливание: {self.loop_mode})"
                style = "default"
            self.status.set_text((style, status_text))
            if self.main_loop:
                self.main_loop.draw_screen()
        except Exception as e:
            self.set_notification(f"Ошибка статуса: {str(e)[:20]}", "error")
            print(f"Ошибка обновления статуса: {e}\n{traceback.format_exc()}", file=sys.stderr)

    async def auth_yandex(self):
        """Авторизация в Yandex Music."""
        try:
            if not YANDEX_TOKEN:
                self.set_notification("Токен не найден, перейдите в настройки (s)", "error")
                return False
            self.status.set_text(("default", "Авторизация..."))
            async with asyncio.timeout(10):
                self.yandex_client = await asyncio.to_thread(Client(YANDEX_TOKEN).init)
            self.status.set_text(("default", "Авторизация успешна"))
            return True
        except UnauthorizedError:
            self.set_notification("Неверный токен, перейдите в настройки (s)", "error")
            print(
                f"Ошибка авторизации: неверный токен\n{traceback.format_exc()}",
                file=sys.stderr
            )
            return False
        except asyncio.TimeoutError:
            self.set_notification("Таймаут авторизации", "error")
            print(
                f"Ошибка: таймаут авторизации\n{traceback.format_exc()}",
                file=sys.stderr
            )
            return False
        except Exception as e:
            self.set_notification(f"Ошибка авторизации: {str(e)[:30]}", "error")
            print(f"Ошибка авторизации: {e}\n{traceback.format_exc()}", file=sys.stderr)
            return False

    def setup_mpris(self):
        """Настройка MPRIS для Linux."""
        if Server is None or MprisAdapter is None:
            self.set_notification("MPRIS: установите python-mpris-server", "error")
            print(
                "MPRIS не поддерживается: python-mpris-server не установлена",
                file=sys.stderr
            )
            return

        class MusicliAdapter(MprisAdapter):
            def __init__(self, app):
                self.app = app

            def get_current_position(self):
                return (
                    int(self.app.player.time_pos * 1000000)
                    if self.app.player.time_pos
                    else 0
                )

            def get_duration(self):
                return (
                    int(self.app.player.duration * 1000000)
                    if self.app.player.duration
                    else 0
                )

            def get_metadata(self):
                if self.app.current_track:
                    title, track = self.app.current_track
                    metadata = {
                        "xesam:title": title.split(" - ")[0],
                        "xesam:artist": (
                            [title.split(" - ")[1]]
                            if " - " in title
                            else ["Неизвестный артист"]
                        ),
                        "mpris:trackid": f"/org/mpris/MediaPlayer2/Track/{id(track)}",
                        "mpris:length": self.get_duration(),
                    }
                    if hasattr(track, 'cover_uri') and track.cover_uri:
                        metadata["mpris:artUrl"] = "https://" + track.cover_uri.replace('%%', '200x200')
                    return metadata
                return {}

            def get_playstate(self):
                return PlayState.PLAYING if self.app.is_playing else PlayState.PAUSED

            def play(self):
                self.app.toggle_play_pause()

            def pause(self):
                self.app.toggle_play_pause()

            def next(self):
                self.app.play_next()

            def previous(self):
                self.app.play_previous()

        try:
            self.mpris_server = Server(name="Musicli", adapter=MusicliAdapter(self))
            self.mpris_server.publish()
            self.set_notification("MPRIS успешно настроен")
        except Exception as e:
            self.set_notification(f"Ошибка MPRIS: {str(e)[:30]}", "error")
            print(f"Ошибка MPRIS: {e}\n{traceback.format_exc()}", file=sys.stderr)

    async def load_user_library(self):
        """Загрузка библиотеки 'Мне нравится'."""
        try:
            self.status.set_text(("default", "Загрузка библиотеки..."))
            async with asyncio.timeout(30):
                liked_tracks = await asyncio.to_thread(
                    self.yandex_client.users_likes_tracks
                )
                if liked_tracks:
                    tracks = liked_tracks.fetch_tracks()
                    self.library_tracks = [
                        (
                            f"{track.title} - {track.artists[0].name if track.artists else 'Неизвестный артист'}",
                            track,
                        )
                        for track in tracks
                    ]
                    self.update_library()
                else:
                    self.set_notification("Библиотека пуста")
            self.status.set_text(("default", "Сейчас играет: Ничего"))
        except asyncio.TimeoutError:
            self.set_notification("Таймаут загрузки библиотеки", "error")
            print(
                f"Ошибка: таймаут загрузки библиотеки\n{traceback.format_exc()}",
                file=sys.stderr
            )
            self.update_library()
        except Exception as e:
            self.set_notification(f"Ошибка загрузки: {str(e)[:30]}", "error")
            print(
                f"Ошибка загрузки библиотеки: {e}\n{traceback.format_exc()}",
                file=sys.stderr
            )
            self.update_library()

    async def load_wave_batch(self, initial=False, based_on_track=None):
        """Загрузка партии треков для 'Моя волна' без повторов."""
        try:
            queue_param = self.last_queue_id if self.last_queue_id else None
            station_id = self.station_id
            if based_on_track and initial:
                station_id = f"track:{based_on_track.id}"
            tracks_data = await asyncio.to_thread(
                self.yandex_client.rotor_station_tracks,
                station_id,
                queue=queue_param,
            )
            if tracks_data and tracks_data.sequence:
                added = 0
                for item in tracks_data.sequence:
                    track = item.track
                    if track.id not in self.wave_track_ids:
                        artist = (
                            track.artists[0].name if track.artists else "Неизвестный артист"
                        )
                        self.queue.append((f"{track.title} - {artist}", track))
                        self.wave_track_ids.add(track.id)
                        added += 1
                if added > 0:
                    self.last_queue_id = tracks_data.sequence[-1].track.id
                self.update_queue()
                if initial:
                    self.set_notification(f"Добавлено {added} треков в волну")
                if added > 0 and self.auto_play and not self.is_playing:
                    self.play_next()
                return added
            else:
                self.set_notification("Не удалось загрузить треки волны", "error")
                print(
                    f"Не удалось загрузить треки для 'Моя волна'\n{traceback.format_exc()}",
                    file=sys.stderr
                )
                return 0
        except Exception as e:
            self.set_notification(f"Ошибка волны: {str(e)[:30]}", "error")
            print(
                f"Ошибка загрузки 'Моя волна': {e}\n{traceback.format_exc()}",
                file=sys.stderr
            )
            return 0

    async def play_my_wave(self, based_on_track=None):
        """Запуск воспроизведения 'Моя волна'."""
        try:
            self.status.set_text(("default", "Загрузка Моя волна..."))
            self.my_wave_active = True
            self.last_queue_id = None
            self.wave_track_ids.clear()  # Очистка множества треков при новом запуске
            self.queue = []
            self.update_queue()
            total_added = 0
            for _ in range(6):
                added = await self.load_wave_batch(initial=True, based_on_track=based_on_track)
                total_added += added
                if added == 0:
                    break
            self.set_notification(f"Моя волна загружена ({total_added} треков)")
            if not self.is_playing and self.auto_play:
                self.play_next()
            self.update_status()
        except asyncio.TimeoutError:
            self.set_notification("Таймаут загрузки Моя волна", "error")
            print(
                f"Ошибка: таймаут загрузки 'Моя волна'\n{traceback.format_exc()}",
                file=sys.stderr
            )
        except Exception as e:
            self.set_notification(f"Ошибка Моя волна: {str(e)[:30]}", "error")
            print(f"Ошибка 'Моя волна': {e}\n{traceback.format_exc()}", file=sys.stderr)

    async def load_next_wave_batch(self, _loop=None, _data=None):
        """Асинхронная подгрузка следующей партии треков для 'Моя волна'."""
        if self.my_wave_active:
            await self.load_wave_batch()

    def search_tracks(self, query: str):
        """Поиск треков по запросу."""
        try:
            query = query.strip()
            self.search_results = []
            ym_results = self.yandex_client.search(query, type_="track")
            if ym_results and ym_results.tracks and ym_results.tracks.results:
                for track in ym_results.tracks.results[:10]:
                    artist = (
                        track.artists[0].name if track.artists else "Неизвестный артист"
                    )
                    self.search_results.append((f"{track.title} - {artist}", track))
                self.mode = "search"
                self.library_focus = 0
                self.set_notification(f"Найдено {len(self.search_results)} треков")
                self.update_library()
                if self.auto_play and not self.is_playing and self.search_results:
                    self.queue.append(self.search_results[0])
                    self.play_next()
            else:
                self.set_notification(f"Ничего не найдено: {query[:20]}")
                self.mode = "library"
                self.update_library()
            self.main_widget.focus_position = "body"
            self.main_widget.body.focus_position = 0
        except Exception as e:
            self.set_notification(f"Ошибка поиска: {str(e)[:20]}", "error")
            print(f"Ошибка поиска: {e}\n{traceback.format_exc()}", file=sys.stderr)
            self.mode = "library"
            self.update_library()

    def play_next(self):
        """Воспроизведение следующего трека."""
        try:
            if self.my_wave_active and len(self.queue) < 5:
                asyncio.get_running_loop().create_task(self.load_next_wave_batch())
            if not self.queue and self.loop_mode != "track":
                self.current_track = None
                self.is_playing = False
                self.player.stop()
                self.set_notification("Очередь пуста")
                self.update_status()
                self.update_queue()
                return

            name, track = self.queue.pop(0) if self.queue else self.current_track
            if self.current_track and self.loop_mode == "queue":
                self.queue.append(self.current_track)
            elif self.current_track:
                self.played_tracks.append(self.current_track)
            self.current_track = (name, track)
            self.is_playing = True
            self.update_queue()
            self.update_status()

            download_info = track.get_download_info(get_direct_links=True)
            if download_info:
                self.player.play(download_info[0].direct_link)

                def on_eof(name, value):
                    if value and (self.is_playing or self.auto_play):
                        if self.loop_mode == "track":
                            try:
                                self.player.seek(0, "absolute")
                            except Exception as e:
                                print(f"Ошибка seek: {e}", file=sys.stderr)
                                download_info = self.current_track[1].get_download_info(get_direct_links=True)
                                if download_info:
                                    self.player.play(download_info[0].direct_link)
                                else:
                                    self.play_next()
                        elif self.loop_mode == "queue" and self.current_track:
                            self.queue.append(self.current_track)
                            self.play_next()
                        else:
                            self.play_next()

                self.player.observe_property("eof-reached", on_eof)
                self.player.pause = False
            else:
                self.set_notification("Нет ссылки на трек", "error")
                print(
                    f"Не удалось получить ссылку на трек\n{traceback.format_exc()}",
                    file=sys.stderr
                )
                self.play_next()
            self.update_status()
        except Exception as e:
            self.set_notification(f"Ошибка: {str(e)[:20]}", "error")
            print(
                f"Ошибка воспроизведения: {e}\n{traceback.format_exc()}",
                file=sys.stderr
            )
            self.play_next()

    def play_previous(self):
        """Воспроизведение предыдущего трека."""
        try:
            if not self.played_tracks:
                self.set_notification("Нет предыдущих треков")
                return

            if self.current_track:
                self.queue.insert(0, self.current_track)
            name, track = self.played_tracks.pop()
            self.current_track = (name, track)
            self.is_playing = True
            self.update_queue()
            self.update_status()

            download_info = track.get_download_info(get_direct_links=True)
            if download_info:
                self.player.play(download_info[0].direct_link)

                def on_eof(name, value):
                    if value and (self.is_playing or self.auto_play):
                        if self.loop_mode == "track":
                            try:
                                self.player.seek(0, "absolute")
                            except Exception as e:
                                print(f"Ошибка seek: {e}", file=sys.stderr)
                                download_info = self.current_track[1].get_download_info(get_direct_links=True)
                                if download_info:
                                    self.player.play(download_info[0].direct_link)
                                else:
                                    self.play_next()
                        elif self.loop_mode == "queue" and self.current_track:
                            self.queue.append(self.current_track)
                            self.play_next()
                        else:
                            self.play_next()

                self.player.observe_property("eof-reached", on_eof)
                self.player.pause = False
            else:
                self.set_notification("Нет ссылки на трек", "error")
                print(
                    f"Не удалось получить ссылку на трек\n{traceback.format_exc()}",
                    file=sys.stderr
                )
                self.play_previous()
            self.update_status()
        except Exception as e:
            self.set_notification(f"Ошибка: {str(e)[:20]}", "error")
            print(
                f"Ошибка воспроизведения: {e}\n{traceback.format_exc()}",
                file=sys.stderr
            )
            self.play_previous()

    def toggle_play_pause(self):
        """Переключение воспроизведения/паузы."""
        try:
            if self.is_playing:
                self.player.pause = not self.player.pause
                self.is_playing = not self.player.pause
                self.update_status()
            elif self.current_track:
                self.player.pause = False
                self.is_playing = True
                self.update_status()
            elif self.queue:
                self.play_next()
            if self.main_loop:
                try:
                    self.main_loop.draw_screen()
                except Exception as e:
                    print(f"Ошибка отрисовки: {e}\n{traceback.format_exc()}", file=sys.stderr)
        except Exception as e:
            self.set_notification(f"Ошибка: {str(e)[:20]}", "error")
            print(
                f"Ошибка воспроизведения: {e}\n{traceback.format_exc()}",
                file=sys.stderr
            )

    def toggle_loop_mode(self):
        """Переключение режима зацикливания."""
        if self.loop_mode == "off":
            self.loop_mode = "track"
        elif self.loop_mode == "track":
            self.loop_mode = "queue"
        else:
            self.loop_mode = "off"
        save_config(loop_mode=self.loop_mode)
        self.set_notification(f"Зацикливание: {self.loop_mode}")
        self.update_status()

    def handle_settings_input(self, key):
        """Обработка ввода на экране настроек."""
        try:
            if key == "enter":
                new_token = self.settings_token_input.edit_text.strip()
                new_auto_play = self.settings_auto_play.get_state()
                new_auto_wave = self.settings_auto_wave.get_state()
                new_theme = "dark"
                if self.settings_theme_light.get_state():
                    new_theme = "light"
                elif self.settings_theme_transparent.get_state():
                    new_theme = "transparent"
                new_loop_mode = "off"
                if self.settings_loop_track.get_state():
                    new_loop_mode = "track"
                elif self.settings_loop_queue.get_state():
                    new_loop_mode = "queue"
                
                if not new_token:
                    self.set_notification("Токен не может быть пустым", "error")
                    return
                
                self.token_changed = new_token != YANDEX_TOKEN
                theme_changed = new_theme != self.theme
                save_config(
                    token=new_token,
                    auto_play=new_auto_play,
                    auto_wave=new_auto_wave,
                    theme=new_theme,
                    loop_mode=new_loop_mode
                )
                
                self.auto_play = new_auto_play
                self.auto_wave = new_auto_wave
                self.theme = new_theme
                self.loop_mode = new_loop_mode
                
                self.set_notification("Настройки сохранены")
                self.mode = "library"
                self.main_loop.widget = self.main_widget
                self.settings_list.set_focus(0)
                self.settings_focus = 0
                
                if theme_changed:
                    self.main_loop.screen.register_palette(PALETTES[new_theme])
                    self.main_loop.draw_screen()
                if self.token_changed:
                    self.set_notification("Токен изменён, перезапуск...")
                    os.execv(sys.executable, [sys.executable] + sys.argv)
                
            elif key == "esc":
                self.mode = "library"
                self.main_loop.widget = self.main_widget
                self.settings_list.set_focus(0)
                self.settings_focus = 0
                # Восстановить исходные значения
                self.settings_token_input.set_edit_text(YANDEX_TOKEN or "")
                self.settings_auto_play.set_state(self.auto_play)
                self.settings_auto_wave.set_state(self.auto_wave)
                self.settings_theme_dark.set_state(self.theme == "dark")
                self.settings_theme_light.set_state(self.theme == "light")
                self.settings_theme_transparent.set_state(self.theme == "transparent")
                self.settings_loop_off.set_state(self.loop_mode == "off")
                self.settings_loop_track.set_state(self.loop_mode == "track")
                self.settings_loop_queue.set_state(self.loop_mode == "queue")
                self.set_notification("Настройки отменены")
                
            elif key in ("up", "down"):
                max_index = len(self.settings_list.body) - 1
                if key == "up":
                    self.settings_focus = max(0, self.settings_focus - 1)
                else:
                    self.settings_focus = min(max_index, self.settings_focus + 1)
                self.settings_list.set_focus(self.settings_focus)
                if self.main_loop:
                    try:
                        self.main_loop.draw_screen()
                    except Exception as e:
                        print(f"Ошибка отрисовки настроек: {e}\n{traceback.format_exc()}", file=sys.stderr)
                
        except Exception as e:
            self.set_notification(f"Ошибка: {str(e)[:20]}", "error")
            print(f"Ошибка в настройках: {e}\n{traceback.format_exc()}", file=sys.stderr)

    def handle_input(self, key):
        """Обработка ввода клавиш."""
        if self.mode == "settings":
            self.handle_settings_input(key)
            return

        try:
            # Подтверждение поиска или добавление трека
            if key == "enter":
                if self.mode == "search" and self.search_input.edit_text:
                    self.search_query = self.search_input.edit_text
                    self.search_tracks(self.search_query)
                    self.search_input.set_edit_text("")
                elif self.mode == "library" or self.mode == "search":
                    selected = self.get_selected_track()
                    if selected:
                        self.queue.append(selected)
                        self.update_queue()
                        self.set_notification("Трек добавлен")
                        if not self.is_playing and self.auto_play:
                            self.play_next()
            # Удаление трека из очереди
            elif key == "d" and self.mode == "queue" and self.queue:
                if 0 <= self.queue_focus < len(self.queue):
                    removed_track = self.queue.pop(self.queue_focus)
                    self.queue_focus = (
                        min(self.queue_focus, len(self.queue) - 1) if self.queue else 0
                    )
                    self.update_queue()
                    self.set_notification("Трек удалён")
                    if not self.queue and self.current_track == removed_track:
                        self.current_track = None
                        self.is_playing = False
                        self.player.stop()
                        self.update_status()
            # Возврат к библиотеке
            elif key == "h":
                self.mode = "library"
                self.search_query = ""
                self.search_input.set_edit_text("")
                self.search_results = []
                self.update_library()
                self.main_widget.focus_position = "body"
                self.main_widget.body.focus_position = 0
                self.set_notification("Библиотека")
            # Запуск "Моя волна"
            elif key == "w":
                loop = asyncio.get_running_loop()
                loop.create_task(self.play_my_wave())
                self.set_notification("Загрузка Моя волна...")
            # Открытие экрана настроек
            elif key == "s":
                self.mode = "settings"
                self.main_loop.widget = self.settings_widget
                self.settings_list.set_focus(0)
                self.settings_focus = 0
                self.set_notification("Настройки")
            # Переключение зацикливания
            elif key == "l":
                self.toggle_loop_mode()
            # Выход из приложения
            elif key == "q":
                raise urwid.ExitMainLoop()
            # Пуск/пауза
            elif key == "p":
                self.toggle_play_pause()
            # Следующий трек
            elif key == "n":
                self.play_next()
            # Предыдущий трек
            elif key == "b":
                self.play_previous()
            # Вход в режим поиска
            elif key == "/":
                self.mode = "search"
                self.search_query = ""
                self.search_input.set_edit_text("")
                self.search_results = []
                self.update_library()
                self.main_widget.focus_position = "header"
                self.main_widget.header.focus_position = 0
            # Переключение между библиотекой и очередью
            elif key == "tab":
                if self.mode == "library" or self.mode == "search":
                    self.mode = "queue"
                    self.main_widget.focus_position = "body"
                    self.main_widget.body.focus_position = 1
                else:
                    self.mode = "library"
                    self.main_widget.focus_position = "body"
                    self.main_widget.body.focus_position = 0
                self.update_library()
                self.update_queue()
            # Отмена поиска
            elif key == "esc" and self.mode == "search":
                self.mode = "library"
                self.search_query = ""
                self.search_input.set_edit_text("")
                self.search_results = []
                self.update_library()
                self.main_widget.focus_position = "body"
                self.main_widget.body.focus_position = 0
                self.set_notification("Поиск отменён")
            # Листание треков
            elif key in ("up", "down"):
                if self.mode == "library" or self.mode == "search":
                    tracks = (
                        self.search_results
                        if self.mode == "search"
                        else self.library_tracks
                    )
                    if tracks:
                        max_index = len(tracks) - 1
                        if key == "up":
                            self.library_focus = max(0, self.library_focus - 1)
                        else:
                            self.library_focus = min(max_index, self.library_focus + 1)
                        self.library_list.set_focus(self.library_focus)
                        self.update_library()
                elif self.mode == "queue":
                    if self.queue:
                        max_index = len(self.queue) - 1
                        if key == "up":
                            self.queue_focus = max(0, self.queue_focus - 1)
                        else:
                            self.queue_focus = min(max_index, self.queue_focus + 1)
                        self.queue_list.set_focus(self.queue_focus)
                        self.update_queue()
        except Exception as e:
            if isinstance(e, urwid.ExitMainLoop):
                raise urwid.ExitMainLoop()
            self.set_notification(f"Ошибка: {str(e)[:20]}", "error")
            print(f"Ошибка ввода: {e}\n{traceback.format_exc()}", file=sys.stderr)

async def startup(app):
    """Запуск приложения."""
    try:
        if not await app.auth_yandex():
            app.mode = "settings"
            app.main_loop.widget = app.settings_widget
            app.settings_list.set_focus(0)
            app.settings_focus = 0
            return
        app.main_loop.widget = app.main_widget
        app.setup_mpris()
        await app.load_user_library()
        if app.auto_wave:
            if app.library_tracks:
                loop = asyncio.get_running_loop()
                loop.create_task(app.play_my_wave(based_on_track=app.library_tracks[0][1]))
            else:
                loop = asyncio.get_running_loop()
                loop.create_task(app.play_my_wave())
    except Exception as e:
        app.set_notification(f"Ошибка запуска: {str(e)[:20]}", "error")
        print(f"Ошибка запуска: {e}\n{traceback.format_exc()}", file=sys.stderr)

def main():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    ev_loop = urwid.AsyncioEventLoop(loop=loop)
    app = MusicApp()
    app.main_loop = urwid.MainLoop(
        app.current_widget,
        palette=PALETTES[app.theme],
        event_loop=ev_loop,
        unhandled_input=app.handle_input,
    )
    try:
        loop.create_task(startup(app))
        # Периодическое обновление статуса для времени трека
        def update_status_periodically(loop, app):
            try:
                app.update_status()
                app.main_loop.set_alarm_in(1.0, update_status_periodically, app)
            except Exception as e:
                print(f"Ошибка периодического обновления статуса: {e}\n{traceback.format_exc()}", file=sys.stderr)
        app.main_loop.set_alarm_in(1.0, update_status_periodically, app)
        app.main_loop.run()
    except Exception as e:
        print(f"Критическая ошибка: {e}\n{traceback.format_exc()}", file=sys.stderr)
        tasks = [task for task in asyncio.all_tasks(loop) if task is not asyncio.current_task(loop)]
        for task in tasks:
            task.cancel()
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.close()
        sys.exit(1)

if __name__ == "__main__":
    main()

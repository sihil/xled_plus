import pytest
from xled.control import ControlInterface

from xled_plus.multicontrol import MultiHighControlInterface

MASTER = "10.0.0.1"
SLAVE = "10.0.0.2"


class FakeResponse(dict):
    @property
    def data(self):
        return self


class FakeDevices:
    def __init__(self):
        self.devices = {
            MASTER: {"leds": 7, "sync": {"mode": "master"}, "next_movie_id": 4},
            SLAVE: {"leds": 4, "sync": {"mode": "slave"}, "next_movie_id": 9},
        }
        self.mode_changes = []
        self.rt_frames = []

    def install(self, monkeypatch):
        fake = self

        def get_device_info(self):
            return FakeResponse(
                number_of_led=fake.devices[self.host]["leds"],
                fw_family="G",
                bytes_per_led=4,
                led_profile="RGBW",
                max_movies=55,
                mac="00:00:00:00:00:00",
            )

        def get_led_movie_config(self):
            return FakeResponse(sync=fake.devices[self.host]["sync"])

        def set_mode(self, mode):
            fake.mode_changes.append((self.host, mode))
            return FakeResponse(code=1000)

        def set_rt_frame_socket(self, frame, version, leds_number=None):
            fake.rt_frames.append(
                (self.host, self.udpclient, self.udpclient.destination_host, frame.read())
            )

        def get_movies(self):
            return FakeResponse(available_frames=1000, movies=[])

        def set_movies_new(self, *args):
            return FakeResponse(id=fake.devices[self.host]["next_movie_id"])

        methods = {
            "get_device_info": get_device_info,
            "firmware_version": lambda self: FakeResponse(version="2.11.0"),
            "get_led_config": lambda self: FakeResponse(strings=[]),
            "get_mode": lambda self: FakeResponse(mode="movie"),
            "get_led_movie_config": get_led_movie_config,
            "set_mode": set_mode,
            "set_rt_frame_socket": set_rt_frame_socket,
            "get_movies": get_movies,
            "set_movies_new": set_movies_new,
            "set_movies_full": lambda self, movie: FakeResponse(code=1000),
            "get_movies_current": lambda self: FakeResponse(id=0),
            "set_movies_current": lambda self, movie_id: FakeResponse(code=1000),
        }
        for name, func in methods.items():
            monkeypatch.setattr(ControlInterface, name, func)
        return self


@pytest.fixture
def devices(monkeypatch):
    return FakeDevices().install(monkeypatch)


@pytest.fixture
def ctr(devices):
    return MultiHighControlInterface([MASTER, SLAVE])


def frame_of(ctr, rgb):
    return ctr.make_solid_pattern(rgb)


def test_master_device_is_the_interface_itself(ctr):
    # A second ControlInterface for the master logs in separately, which
    # invalidates the other session's token and the device then drops
    # real-time frames sent with it.
    assert ctr.ctrlst[0] is ctr


def test_all_devices_share_one_udp_client(ctr):
    assert all(c.udpclient is ctr.udpclient for c in ctr.ctrlst)


def test_rt_frame_switches_every_device_to_rt(ctr, devices):
    ctr.show_rt_frame(frame_of(ctr, (255, 0, 0)))

    assert (MASTER, "rt") in devices.mode_changes
    assert (SLAVE, "rt") in devices.mode_changes


def test_rt_frame_sends_each_device_its_slice(ctr, devices):
    pattern = [ctr.make_pixel(i, 0, 0) for i in range(ctr.num_leds)]

    ctr.show_rt_frame(pattern)

    sent = {host: (dest, payload) for host, _, dest, payload in devices.rt_frames}
    assert sent[MASTER] == (MASTER, b"".join(pattern[:7]))
    assert sent[SLAVE] == (SLAVE, b"".join(pattern[7:]))


def test_movie_mode_switches_every_device_back(ctr, devices):
    ctr.show_rt_frame(frame_of(ctr, (255, 0, 0)))
    devices.mode_changes.clear()

    ctr.set_mode("movie")

    assert devices.mode_changes == [(MASTER, "movie"), (SLAVE, "movie")]


def test_upload_movie_returns_the_master_movie_id(ctr):
    movie = ctr.to_movie([frame_of(ctr, (0, 0, 255))])

    assert ctr.upload_movie(movie, 25, "blue") == 4

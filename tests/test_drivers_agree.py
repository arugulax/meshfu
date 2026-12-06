import inspect
import pytest
from meshfu.drivers.base import Driver
from meshfu.drivers.demo import DemoDriver
from meshfu.drivers.meshcore_driver import MeshCoreDriver
from meshfu.drivers.meshtastic_driver import MeshtasticDriver
from meshfu.drivers.meshtastic_mqtt import MeshtasticMqttDriver

DRIVERS = [DemoDriver, MeshtasticDriver, MeshCoreDriver, MeshtasticMqttDriver]
try:
    from meshfu.drivers.reticulum_driver import ReticulumDriver
    DRIVERS.append(ReticulumDriver)
except ImportError:
    pass


@pytest.mark.parametrize("cls", DRIVERS)
def test_every_driver_takes_the_arguments_the_server_sends(cls):
    """The server calls a driver's methods by name with named arguments; a driver that names one differently fails only on a real radio."""
    for name in Driver.CALLABLE:
        base = [p for p in inspect.signature(getattr(Driver, name)).parameters if p != "self"]
        mine = inspect.signature(getattr(cls, name)).parameters
        missing = [p for p in base if p not in mine]
        assert not missing, "%s.%s lacks %s" % (cls.__name__, name, missing)

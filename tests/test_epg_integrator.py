import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


SOURCE = Path(__file__).resolve().parents[1] / "src" / "engine" / "epg_integrator.py"


def module(name, **attributes):
	result = types.ModuleType(name)
	result.__dict__.update(attributes)
	return result


class FakeActionMap:
	def __init__(self, parent, context, actions, priority):
		self.actions = actions
		self.priority = priority
		parent.helpList.append((context, actions))


def load_integrator(epg_class, epg_base=None, grid_class=None):
	modules = {}
	for name in ("test_plugin", "test_plugin.engine", "test_plugin.engine.tools", "Screens", "Components", "Plugins"):
		modules[name] = module(name, __path__=[])
	modules.update({
		"test_plugin.engine.tools.logger": module("logger", log=Mock()),
		"test_plugin.engine.tools.lang": module("lang", _=lambda text: text),
		"test_plugin.engine.tools.util": module("util", toString=str),
		"test_plugin.engine.tools.stbinfo": module("stbinfo", stbinfo=types.SimpleNamespace(sw_distro="test")),
		"Screens.MessageBox": module("MessageBox", MessageBox=object),
		"Components.config": module("config", config=types.SimpleNamespace(), ConfigSelectionNumber=type("ConfigSelectionNumber", (), {})),
		"Components.ActionMap": module("ActionMap", HelpableActionMap=FakeActionMap),
		"Screens.EpgSelection": module("EpgSelection", EPGSelection=epg_class),
	})
	if epg_base is not None:
		modules["Screens.EpgSelection"].EPGSelectionBase = epg_base
	if grid_class is not None:
		modules["Screens.EpgSelectionGrid"] = module("EpgSelectionGrid", EPGSelectionGrid=grid_class)
	spec = importlib.util.spec_from_file_location("test_plugin.engine.epg_integrator", SOURCE)
	integrator = importlib.util.module_from_spec(spec)
	with patch.dict(sys.modules, modules):
		spec.loader.exec_module(integrator)
		integrator.inject_archive_into_epg()
	return integrator


class Screen(dict):
	def __init__(self):
		super().__init__()
		self.helpList = []


class EpgIntegratorTests(unittest.TestCase):
	def test_legacy_screen_and_separate_grid_are_injected(self):
		class Legacy(Screen):
			pass

		class Grid(Screen):
			pass

		integrator = load_integrator(Legacy, grid_class=Grid)
		for screen in (Legacy(), Grid()):
			with patch.object(integrator, "play_archive_entry") as play:
				screen["ArchivCZSKArchiveActions"].actions["play"][0]()
				play.assert_called_once_with(screen, False)

	def test_factory_screens_are_injected_once(self):
		class Base(Screen):
			def __init__(self):
				super().__init__()
				self.native_play = Mock(return_value=1)
				self["epgcatchupactions"] = FakeActionMap(self, "native", {"play": (self.native_play, "native")}, -2)

		class Grid(Base):
			pass

		class Single(Base):
			pass

		class Factory(Single):
			def __new__(cls, kind=None):
				if cls is Factory:
					return {"grid": Grid, "single": Single}[kind]()
				return dict.__new__(cls)

		integrator = load_integrator(Factory, epg_base=Base, grid_class=Grid)
		class PluginEpg(Factory):
			pass

		for screen in (Factory("grid"), Factory("single"), PluginEpg()):
			self.assertEqual([entry[0] for entry in screen.helpList], ["native", "ArchivCZSKArchivePlayActions"])
			with patch.object(integrator, "play_archive_entry") as play:
				play.return_value = 1
				# Native catch-up can be enabled after the injected action is bound.
				maps = [screen["ArchivCZSKArchiveActions"], screen["epgcatchupactions"]]
				for action_map in sorted(maps, key=lambda item: item.priority):
					if action_map.actions["play"][0]():
						break
				screen.native_play.assert_called_once_with()
				play.assert_not_called()
				maps.remove(screen["epgcatchupactions"])
				for action_map in sorted(maps, key=lambda item: item.priority):
					if action_map.actions["play"][0]():
						break
				play.assert_called_once_with(screen, False)

	def test_play_is_ignored_while_inline_dialog_is_open(self):
		class Legacy(Screen):
			pass

		integrator = load_integrator(Legacy)
		screen = Legacy()
		screen.ChoiceBoxDialog = object()
		with patch.object(integrator, "play_archive_entry") as play:
			self.assertEqual(screen["ArchivCZSKArchiveActions"].actions["play"][0](), 0)
			play.assert_not_called()
			screen.ChoiceBoxDialog = None
			screen["ArchivCZSKArchiveActions"].actions["play"][0]()
			play.assert_called_once_with(screen, False)

	def test_play_uses_active_vertical_list_and_legacy_list(self):
		class Legacy(Screen):
			pass

		integrator = load_integrator(Legacy)
		event = types.SimpleNamespace(getBeginTime=lambda: 1, getDuration=lambda: 100)
		service = "service-reference"
		selected = Mock()
		selected.getCurrent.return_value = (event, service)
		channel_list = Mock()
		run_shortcut = Mock()
		session = object()
		modules = {
			"test_plugin.client": module("test_plugin.client", __path__=[]),
			"test_plugin.client.shortcut": module("shortcut", run_shortcut=run_shortcut),
			"test_plugin.engine.httpserver": module("httpserver", ArchivCZSKHttpServer=Mock()),
			"test_plugin.gsession": module("gsession", GlobalSession=types.SimpleNamespace(getSession=lambda: session)),
		}
		with patch.dict(sys.modules, modules), patch.object(integrator, "ensure_supporter", return_value=True):
			for active_list in (None, 2, "cooltv"):
				screen = Legacy()
				screen["list"] = selected if active_list in (None, "cooltv") else channel_list
				if active_list == 2:
					screen.activeList = active_list
					screen["list2"] = selected
				if active_list == "cooltv":
					selected.eCJvrXlkJ.return_value = (event, service)
				integrator.play_archive_entry(screen, cooltv=active_list == "cooltv")
				run_shortcut.assert_called_with(session, None, "archive", {
					"sref": service, "event_begin": 1, "event_end": 101,
				}, True)
			self.assertEqual(run_shortcut.call_count, 3)
			channel_list.getCurrent.assert_not_called()


if __name__ == "__main__":
	unittest.main()

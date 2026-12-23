# -*- coding: utf-8 -*-
'''
Created on 21.10.2012

@author: marko
'''
import os, traceback
import gettext
import importlib
from Components.config import config, ConfigSubsection, ConfigSelection, ConfigYesNo, ConfigText, ConfigNumber, ConfigIP, ConfigPassword, ConfigDirectory, getConfigListEntry
import copy
import uuid
from hashlib import md5
from functools import partial
from time import time

from .tools import util, parser
from .tools.lang import get_language_id
from .tools.logger import log
from .tools.lang import _
from .tools.stbinfo import stbinfo
from ..resources.repositories.config import global_addon_settings, get_available_player_values
from ..gui import menu, info, shortcuts, download
from .contentprovider import VideoAddonContentProvider
from .bgservice import AddonBackgroundService
from .httpserver import ArchivCZSKHttpServer, AddonHttpRequestHandler
from ..settings import ConfigSelectionTr
from ..compat import DMM_IMAGE

from ..py3compat import *

class UnsupportedArchException(Exception):
	pass

class Addon(object):

	def __init__(self, info, repository):
		self.repository = repository
		self.info = info

		self.id = info.id
		self.name = info.name
		self.version = info.version
		#self.description = info.get_description(get_language_id())
		self.changelog_path = info.changelog_path
		self.path = info.path
		self.relative_path = os.path.relpath(self.path, repository.path)
		self.supported = True
		self.dependencies_checked = False
		self.integrity = None
		self.last_bugreport = 0
		self.broken_msg = None

		log.info("%s - initializing", self)

		self._updater = repository._updater
		self.__need_update = None
		self.remote_hash = None

		# load settings
		self.settings = AddonSettings(self, os.path.join(self.path, self.repository.addon_settings_relpath))

		# load languages
		self.language = AddonLanguage(self, os.path.join(self.path, self.repository.addon_languages_relpath))

		# this is the function, that should be called on direct call
		self.entry_point = None
		self.e2_main_menu_plugin = None
		self.bgservice = AddonBackgroundService(self.name)
		self.global_cfg_cbks = []
		self.update_main_menu_shortcut()

	def __repr__(self):
		return "%s(%s-%s)" % (self.__class__.__name__, self.name, self.version)

	def get_real_id(self):
		# this will return real (physical) addon ID - used to get parent ID on virtual addon
		return getattr(self, 'real_id', self.id)

	def update(self):
		if self.__need_update:
			ret = self._updater.update_addon(self)
			if ret:
				self.__need_update = False
			return ret
		else:
			return False

	def check_update(self, load_xml=True, force_update=False):
		self.__need_update, self.broken_msg = self._updater.check_addon(self, load_xml)
		if force_update:
			self.__need_update = True
		elif self.__need_update and not self.is_enabled():
			self.__need_update = False
			log.info("%s update is available, but addon is disabled - skipping update", self)

		return self.__need_update

	def need_update(self):
		return self.__need_update

	def remove(self):
		self._updater.remove_addon(self)

	def get_language_id(self):
		lang_id = self.get_setting('addon_lang')

		if lang_id == 'auto':
			lang_id = get_language_id()

		return lang_id

	def get_localized_string(self, s):
		return self.language.get_localized_string(s, self.get_language_id())

	def setting_exist(self, setting_id):
		return self.settings.setting_exist(setting_id)

	def get_setting(self, setting_id):
		return self.settings.get_setting(setting_id)

	def set_setting(self, setting_id, value):
		return self.settings.set_setting(setting_id, value)

	def get_info(self, info):
		if info == 'description':
			return self.info.get_description(get_language_id())

		try:
			atr = getattr(self.info, '%s' % info)
		except Exception as e:
			#traceback.print_exc()
			log.error("%s get_info cannot retrieve info - %s" % (self, str(e)))
			return None
		else:
			return atr

	def open_settings(self, session, cb=None):
		def __settings_closed(*args):
			saved = args[0] if len(args) > 0  else False
			if saved:
				log.debug("Settings closed - searching notifiers to call")
			else:
				log.debug("Settings closed without save")

			self.settings.unpause_change_notifiers(saved)
			self.update_main_menu_shortcut()
			if cb:
				cb(*args)

		self.settings.pause_change_notifiers()
		menu.openAddonMenu(session, self, __settings_closed)

	def e2_shortcut(self, session, **kwargs):
		try:
			from ..plugin import main
			return main(session, self.id)
		except:
			try:
				log.error(traceback.format_exc())
			except:
				pass

	def e2_menu(self, menuid, **kwargs):
		if menuid == "mainmenu":
			from ..plugin import main
#			return [(self.name, self.e2_shortcut, self.id, 33)]
			return [(py2_encode_utf8(self.name), partial(main, autorun_addon=self.id), py2_encode_utf8(self.id), 33)]
		else:
			return []

	def update_main_menu_shortcut(self):
		if self.get_setting('main_menu_shortcut'):
			self.install_e2_shortcut()
		else:
			self.uninstall_e2_shortcut()

	def install_e2_shortcut(self):
		if self.e2_main_menu_plugin:
			return

		from Components.PluginComponent import plugins
		from Plugins.Plugin import PluginDescriptor

		log.info("%s adding shortcut to Enigma's main menu" % self)
		self.e2_main_menu_plugin = PluginDescriptor(py2_encode_utf8(self.name), description=py2_encode_utf8(self.get_info('description')), where=PluginDescriptor.WHERE_MENU, fnc=self.e2_menu, needsRestart=False)
		plugins.addPlugin(self.e2_main_menu_plugin)

	def uninstall_e2_shortcut(self):
		if not self.e2_main_menu_plugin:
			return

		log.info("%s uninstalling shortcut from Enigma's main menu" % self)
		from Components.PluginComponent import plugins
		plugins.removePlugin(self.e2_main_menu_plugin)
		self.e2_main_menu_plugin = None

	def open_changelog(self, session):
		info.showChangelog(session, self.name, self.changelog_path)

	def close(self):
		self.bgservice.stop_all()
		self.info = None
		self._updater = None
		self.repository = None

		if self.global_cfg_cbks:
			log.debug("[%s] Removing global config notifier notifiers" % self)

			for cfg, cbk in self.global_cfg_cbks:
				try:
					cfg.removeNotifier(cbk)
				except:
					log.error(traceback.format_exc())

	def is_enabled(self):
		return self.get_setting('enabled')

	def set_enabled(self, enabled):
		self.set_setting('enabled', enabled)
		if enabled:
			if isinstance( self, VideoAddon ):
				self.provider.preload_addon()

	def add_global_change_notifier(self, cfg_element, cbk, initial_call=False, immediate_feedback=False ):
		cfg_element.addNotifier(cbk, initial_call=initial_call, immediate_feedback=immediate_feedback)
		self.global_cfg_cbks.append( (cfg_element, cbk,))

	def add_setting_change_notifier(self, setting_ids, cbk):
		self.settings.add_change_notifier(setting_ids, cbk)

	def get_addon_files(self):
		def is_filtered(file):
			if file.startswith('.') or os.path.basename(file).startswith('.'):
				return True

			for ext in ('.pyo', '.pyc'):
				if file.endswith(ext):
					return True

			return False

		files = []

		for dirpath, _ ,filenames in os.walk(self.path):
			if dirpath.endswith('__pycache__'):
				continue

			for f in filenames:
				if not is_filtered(f):
					files.append(os.path.join(dirpath, f))

		return sorted(files)

	def get_addon_data_hash(self):
		m = md5()
		for file in self.get_addon_files():
			with open(file, 'rb') as f:
				for data in iter(lambda: f.read(8192), b''):
					m.update(data)

		return m.hexdigest()

	def check_addon_integrity(self):
		if not self.remote_hash:
			# remote hash is not known
			log.debug("%s cannot check integrity - remote hash is not known", self)
			return True

		self.integrity = (self.get_addon_data_hash() == self.remote_hash)
		log.debug("%s integrity check result: %s", self, self.integrity)
		return self.integrity

	def set_remote_hash(self, hash):
		self.remote_hash = hash

	def bugreport_sent(self):
		self.last_bugreport = int(time())

	def bugreport_allowed(self):
		return self.need_update() == False and self.integrity == True and (int(time()) - self.last_bugreport) > 600



class XBMCAddon(object):
	def __init__(self, addon):
		self._addon = addon

	def __getattr__(self, attr):
		return getattr(self._addon, attr)

	def getLocalizedString(self, id_language):
		return self._addon.get_localized_string(id_language)

	def getAddonInfo(self, info):
		return self._addon.get_info(info)

	def getSetting(self, setting):
			val = self._addon.get_setting(setting)
			if isinstance(val, bool):
				if val:
					return 'true'
				else:
					return 'false'
			return val

	def setSetting(self, setting, value):
		return self._addon.set_setting(setting, value)


class ToolsAddon(Addon):
	def __init__(self, info, repository):
		Addon.__init__(self, info, repository)
		self.import_package = os.path.basename(info.path)
		self.requires = info.requires

	def init(self):
		importlib.import_module(self.import_package)

	def close(self):
		ArchivCZSKHttpServer.get_instance().unregisterRequestHandler(AddonHttpRequestHandler(self))
		Addon.close(self)

class VideoAddon(Addon):
	def __init__(self, info, repository):
		Addon.__init__(self, info, repository)
		self.import_name = info.import_name
		self.import_package = os.path.basename(info.path)
		self.import_entry_point = info.import_entry_point
		self.import_preload = info.import_preload
		self.requires = info.requires
		if not self.info.deprecated and not self.import_entry_point:
			raise Exception("%s entry point missing in addon.xml" % self)
		# content provider
		self.downloads_path = self.get_setting('download_path')
		self.shortcuts_path = os.path.join(config.plugins.archivCZSK.dataPath.getValue(), self.id)
		self.provider = VideoAddonContentProvider(self, self.downloads_path, self.shortcuts_path)

	def refresh_provider_paths(self, *args, **kwargs):
		self.downloads_path = self.get_setting('download_path')
		self.shortcuts_path = os.path.join(config.plugins.archivCZSK.dataPath.getValue(), self.id)
		self.provider.downloads_path = self.downloads_path
		self.provider.shortcuts_path = self.shortcuts_path

	def open_shortcuts(self, session, cb):
		def callback(*args, **kwargs):
			self.refresh_provider_paths()
			cb and cb(*args, **kwargs)
		shortcuts.openShortcuts(session, self, callback)

	def open_downloads(self, session, cb):
		def callback(*args, **kwargs):
			self.refresh_provider_paths()
			cb and cb(*args, **kwargs)
		download.openAddonDownloads(session, self, callback)

	def close(self):
		ArchivCZSKHttpServer.get_instance().unregisterRequestHandler(AddonHttpRequestHandler(self))
		Addon.close(self)
		self.provider.close()
		self.provider = None

	def is_virtual(self):
		return False

	def init_profile_settings(self):
		config_addon_id = self.id.replace('.', '_')
		setattr(config.plugins.archivCZSK.profiles, config_addon_id, ConfigText())

	def get_profiles(self):
		ret = {}
		config_addon_id = self.id.replace('.', '_')
		profile_value = getattr(config.plugins.archivCZSK.profiles, config_addon_id).value
		if profile_value:
			for p in profile_value.split(','):
				pinfo = p.strip().split(':')
				if len(pinfo) == 2:
					ret[pinfo[0]] = pinfo[1]

		return ret

	def set_profiles(self, profiles):
		profiles = [pid + ':' + pname.replace(',', '').replace(':', '') for pid, pname in profiles.items()]
		profile_setting = getattr(config.plugins.archivCZSK.profiles, self.id.replace('.', '_'))
		profile_setting.value = ','.join(profiles)
		profile_setting.save()

	def add_profile(self, name):
		profiles = self.get_profiles()
		profile_id = str(uuid.uuid4()).split('-')[4]
		profiles[profile_id] = name
		self.set_profiles(profiles)
		return profile_id


class VirtualVideoAddon(VideoAddon):
	def __init__(self, info, repository, profile_id, profile_name):
		self.real_id = info.id
		self.profile_id = profile_id
		self.profile_name = profile_name

		# modify info dictionary
		info = copy.copy(info)
		info.id = self.create_virtual_id(info.id, profile_id)
		info.data_path = info.data_path + '_' + profile_id
		util.make_path(info.data_path)
		info.name = info.name + ' - ' + profile_name

		VideoAddon.__init__(self, info, repository)

	@staticmethod
	def create_virtual_id(real_id, profile_id):
		return real_id + '_' + profile_id

	def is_virtual(self):
		return True

	def rename_profile(self, name):
		addon = self.repository.get_addon(self.real_id)
		profiles = addon.get_profiles()
		if self.profile_id in profiles:
			profiles[self.profile_id] = name
			addon.set_profiles(profiles)
			self.profile_name = name
			self.info.name = addon.name + ' - ' + name
			self.name = self.info.name

	def remove_profile(self):
		# get parent addon
		addon = self.repository.get_addon(self.real_id)
		profiles = addon.get_profiles()
		if self.profile_id in profiles:
			del profiles[self.profile_id]
			addon.set_profiles(profiles)

	def check_addon_integrity(self):
		# virtual addon has no remote hash, so we will check integrity of parent addon
		return self.repository.get_addon(self.real_id).check_addon_integrity()

class DummyGettext(object):
	def __init__(self):
		pass

	def gettext(self, s):
		return s

class XmlGettext(object):
	def __init__(self, language_file_path):
		self.lang_strings = {}
		try:
			el = util.load_xml(language_file_path)
		except Exception:
			log.error("Skipping language file %s" % language_file_path)
		else:
			strings = el.getroot()
			for string in strings.findall('string'):
				string_id = string.attrib.get('id')
				self.lang_strings[string_id] = string.text

			log.debug("Language file %s was successfully loaded" % language_file_path)

	def gettext(self, s):
		return self.lang_strings.get(s, s)


class AddonLanguage(object):
	"""Loading xml language file"""
	language_map = {
		'en':'English',
		'sk':'Slovak',
		'cs':'Czech',
	}

	def __init__(self, addon, languages_dir):
		self.addon = addon
		self.languages = { l: DummyGettext() for l in self.language_map.keys() }
		log.debug("initializing %s - languages", addon)

		if not os.path.isdir(languages_dir):
			log.error("%s cannot load languages, missing %s directory", self, os.path.basename(languages_dir))
			return

		for language_dir in os.listdir(languages_dir):
			if language_dir in self.language_map and os.path.isdir( os.path.join(languages_dir, language_dir, 'LC_MESSAGES') ):
				# directory for gettext localisation exists
				self.languages[language_dir] = self.load_gettext_language(languages_dir, language_dir)
			else:
				language_id = self.language_name_to_id(language_dir)
				if language_id is None:
					log.error("%s unknown language %s, you need to update Language map to use it, skipping..", self, language_dir)
					continue

				self.languages[language_id] = self.load_xml_language(languages_dir, language_id)

		# fix for CS/SK languages
		if isinstance(self.languages['sk'], DummyGettext) and not isinstance(self.languages['cs'], DummyGettext):
			self.languages['sk'] = self.languages['cs']

		if isinstance(self.languages['cs'], DummyGettext) and not isinstance(self.languages['sk'], DummyGettext):
			self.languages['cs'] = self.languages['sk']

	def __repr__(self):
		return "%s[language]" % self.addon

	def load_gettext_language(self, languages_dir, language_id):
		log.debug("%s loading gettext language %s", (self, language_id))
		return gettext.translation(self.addon.get_real_id(), languages_dir, [language_id])

	def load_xml_language(self, languages_dir, language_id):
		language_file_path = os.path.join(languages_dir, self.language_map[language_id], 'strings.xml')
		if os.path.isfile(language_file_path):
			return XmlGettext(language_file_path)
		else:
			log.debug("%s cannot find language file %s, skipping %s language..", self, language_file_path, language_id)
			return DummyGettext()

	def language_name_to_id(self, language_name):
		revert_langs = dict([(item[1], item[0]) for item in list(self.language_map.items())])
		if language_name in revert_langs:
			return revert_langs[language_name]
		else:
			return None

	def get_localized_string(self, string_id, lang_id):
		return self.languages.get(lang_id, 'en').gettext(str(string_id))

	# only for backward compatibility with tools_archivczsk <= 2.15
	def get_language(self):
		return self.addon.get_language_id()

	def close(self):
		self.addon = None



class AddonSettings(object):

	def __init__(self, addon, settings_file):
		log.debug("%s - initializing settings", addon)

		# remove dots from addon.id to resolve issue with load/save config of addon
		addon_id = addon.id.replace('.', '_')

		setattr(config.plugins.archivCZSK.archives, addon_id, ConfigSubsection())
		self.main = getattr(config.plugins.archivCZSK.archives, addon_id)
		self.category_entries = []

		self.main.enabled = ConfigYesNo(default=True)
		self.notifiers_enabled = True
		self.old_settings = {}

		self.addon = addon
		# not every addon has settings
		try:
			settings_parser = parser.XBMCSettingsXMLParser(settings_file)
		except IOError:
			pass
		else:
			self.category_entries = settings_parser.parse()

		self.add_global_settings()
		self.initialize_settings()


	def __repr__(self):
		return "%s[settings]" % self.addon


	def add_global_settings(self):
		def _add_global(cat_label, cat_order, setting):
			for i, ce in enumerate(self.category_entries):
				if ce['label'] == cat_label or cat_order == i:
					ce['subentries'].append(dict({'visible': 'true', 'translator': _}, **setting))
					break
			else:
				self.category_entries.append({
					'label': cat_label,
					'translator': _,
					'subentries': [
						dict({'visible': 'true', 'translator': _}, **setting)
					]
				})

		for category in global_addon_settings:
			for setting in category['subentries']:
					_add_global(category['label'], category.get('order'), setting)


	def initialize_settings(self):
		for entry in self.category_entries:
			for subentry in entry['subentries']:
				self.initialize_entry(subentry)


	def get_configlist_categories(self, export=False):
		def __load_subcategory(idx):
			se = []
			for subentry in self.category_entries[idx]['subentries']:
				if subentry['visible'] == 'true':
					if export:
						se.append(self.export_entry(subentry))
					else:
						if isinstance(subentry['component'], ConfigSelectionTr):
							subentry['component'].translate()

						se.append(getConfigListEntry(py2_encode_utf8( self._get_label(subentry['label'], subentry.get('translator')) ), subentry['component']))
			return se

		categories = []
		for i, entry in enumerate(self.category_entries):
			if entry['label'] == 'general':
				if len(entry['subentries']) == 0 :
					continue
				else:
					category = {'label':_('General'), 'subentries': partial(__load_subcategory, i)}
			else:
				category = {'label':self._get_label(entry['label'], entry.get('translator')), 'subentries': partial( __load_subcategory, i)}

			categories.append(category)

		return categories

	def setting_exist(self, setting_id):
		try:
			getattr(self.main, '%s' % setting_id)
			return True
		except:
			return False

	def get_setting(self, setting_id):
		try:
			if self.setting_exist(setting_id):
				setting = getattr(self.main, '%s' % setting_id)
				if isinstance(setting, ConfigIP):
					return setting.getText()
				return setting.getValue()
			else:
				log.logDebug("Cannot retrieve setting '%s' - %s" % (setting_id, self.addon))
		except:
			log.logError("Cannot retrieve setting '%s' - %s\n%s" % (setting_id, self.addon, traceback.format_exc()))

		return ""

	def get_config_element(self, setting_id):
		try:
			if self.setting_exist(setting_id):
				return getattr(self.main, '%s' % setting_id)
			else:
				log.logDebug("Cannot retrieve config element '%s' - %s" % (setting_id, self.addon))
		except:
			log.logError("Cannot retrieve config element '%s' - %s\n%s" % (setting_id, self.addon, traceback.format_exc()))

		return None

	def set_to_default(self, setting_id):
		config_element = self.get_config_element(setting_id)
		if config_element and str(config_element.value) != str(config_element.default):
			config_element.value = config_element.default
			config_element.save()
			return True
		else:
			return False

	def set_setting(self, setting_id, value):
		try:
			setting = getattr(self.main, '%s' % setting_id)
		except ValueError:
			log.error('%s cannot retrieve setting %s,  Invalid setting id', self, setting_id)
			return False
		else:
			setting.setValue(value)
			setting.save()
			return True

	def dict(self, filter_sensitive=False):
		ret = {}
		for s, e in self.main.dict().items():
			if filter_sensitive and (isinstance(e, ConfigPassword) or getattr(e, '__archivczsk_sensitive', False) or s in ('username', 'pin')):
				continue

			ret[s] = self.get_setting(s)

		return ret

	def _get_label(self, label, translator=None):
		return translator(label) if translator else self.addon.get_localized_string(label)

	def initialize_entry(self, entry):
		# fix dotted id
		entry['id'] = entry['id'].replace('.', '_')

		if entry['type'] == 'bool':
			setattr(self.main, entry['id'], ConfigYesNo(default=(entry['default'] == 'true')))

		elif entry['type'] == 'text':
			if entry['option'] == 'true':
				setattr(self.main, entry['id'], ConfigPassword(default=entry['default'], fixed_size=False))
			else:
				setattr(self.main, entry['id'], ConfigText(default=entry['default'], fixed_size=False))

		elif entry['type'] == 'password':
			setattr(self.main, entry['id'], ConfigPassword(default=entry['default'], fixed_size=False))

		elif entry['type'] == 'enum':
			choicelist = [(str(idx), e) for idx, e in enumerate(entry['lvalues'].split("|"))]
			setattr(self.main, entry['id'], ConfigSelectionTr(partial(self._get_label, translator=entry.get('translator')), default=entry['default'], choices=choicelist))

		elif entry['type'] == 'labelenum':
			choicelist = [(py2_encode_utf8(e), e) for e in entry['values'].split("|")]
			setattr(self.main, entry['id'], ConfigSelectionTr(partial(self._get_label, translator=entry.get('translator')), default=entry['default'], choices=choicelist))

		elif entry['type'] == 'keyenum':
			choicelist = [(py2_encode_utf8(e.split(';')[0]), e.split(';')[1]) for e in entry['values'].split("|")]
			setattr(self.main, entry['id'], ConfigSelectionTr(partial(self._get_label, translator=entry.get('translator')), default=entry['default'], choices=choicelist))

		elif entry['type'] == 'ipaddress':
			setattr(self.main, entry['id'], ConfigIP(default=list(map(int, entry['default'].split('.'))), auto_jump=True))

		elif entry['type'] == 'number':
			setattr(self.main, entry['id'], ConfigNumber(default=int(entry['default'])))

		elif entry['type'] == 'download_path':
			download_path = os.path.join(config.plugins.archivCZSK.downloadsPath.value, self.addon.get_real_id())
			setattr(self.main, entry['id'], ConfigDirectory(default=download_path))

		elif entry['type'] == 'player':
			setattr(self.main, entry['id'], ConfigSelectionTr(partial(self._get_label, translator=entry.get('translator')), default='0', choices=get_available_player_values(True, entry['dvb_ts'] == 'true')))

		else:
			log.error('%s cannot initialize unknown entry %s', self, entry['type'])
			return

		entry['component'] = getattr(self.main, entry['id'])
		setattr(entry['component'], '__archivczsk_sensitive', (entry.get('sensitive') == 'true'))

	def export_entry(self, entry):
		ret = {
			'label': self._get_label(entry['label'], entry.get('translator')),
			'id': entry['id'],
			'type': entry['type'],
			'default': self.get_config_element(entry['id']).default,
			'value': self.get_setting(entry['id'])
		}

		if entry['type'] == 'text':
			if entry['option'] == 'true':
				ret['type'] = 'password'

		elif entry['type'] == 'enum':
			ret['choices'] = [(str(idx), self._get_label(e, entry.get('translator'))) for idx, e in enumerate(entry['lvalues'].split("|"))]
			ret['type'] = 'choice'

		elif entry['type'] == 'labelenum':
			ret['choices'] = [(e, self._get_label(e, entry.get('translator'))) for e in entry['values'].split("|")]
			ret['type'] = 'choice'

		elif entry['type'] == 'keyenum':
			ret['choices'] = [(e.split(';')[0], self._get_label(e.split(';')[1], entry.get('translator'))) for e in entry['values'].split("|")]
			ret['type'] = 'choice'

		elif entry['type'] == 'ipaddress':
			ret['type'] = 'text'

		elif entry['type'] == 'download_path':
			ret['type'] = 'text'

		elif entry['type'] == 'player':
			ret['choices'] = get_available_player_values(True, entry['dvb_ts'] == 'true')
			ret['type'] = 'choice'

		return ret

	def close(self):
		self.addon = None

	def pause_change_notifiers(self):
		self.notifiers_enabled = False
		self.delayed_notifiers = {}

	def unpause_change_notifiers(self, fire_delayed=True):
		if fire_delayed:
			for name in self.delayed_notifiers:
				cbk, value = self.delayed_notifiers[name]

				if self.old_settings[name] != value:
					log.debug("Setting %s changed - calling notifier" % name)
					try:
						cbk(name, value)
					except:
						log.error('Error by calling delayed setting change notification for option "%s"' % name)
						log.error(traceback.format_exc())
				else:
					log.debug("Value of setting %s not changed - not calling notifier" % name)
				self.old_settings[name] = value

		del self.delayed_notifiers
		self.notifiers_enabled = True

	def __call_change_notifier(self, cbk, name, value ):
		if self.old_settings.get(name) == None:
			# store first value to compare it if it's realy changed
			log.debug("First value for setting %s succesfuly stored" % name)
			self.old_settings[name] = value
			return


		if self.notifiers_enabled:
			if self.old_settings[name] != value:
				try:
					cbk(name, value)
				except:
					log.error('Error by calling setting change notification for option "%s"' % name)
					log.error(traceback.format_exc())

				self.old_settings[name] = value
		else:
			# store notification for later
			self.delayed_notifiers[name] = (cbk, value)

	def __add_change_notifier(self, setting_id, cbk):
		try:
			setting = getattr(self.main, '%s' % setting_id)
		except ValueError:
			log.error('%s cannot retrieve setting %s,  Invalid setting id', self, setting_id)
		else:
			setting.addNotifier(lambda c: self.__call_change_notifier(cbk, setting_id, c.value), immediate_feedback=True)

	def add_change_notifier(self, setting_ids, cbk):
		if isinstance(setting_ids, (type(()), type([]))):
			for setting_id in setting_ids:
				self.__add_change_notifier(setting_id, cbk)
		else:
			self.__add_change_notifier(setting_ids, cbk)


class AddonInfo(object):

	def __init__(self, info_file):
		log.info("AddonInfo(%s) initializing.." , '/'.join(info_file.split('/')[-3:]))

		addon_dict = parser.XBMCAddonXMLParser(info_file).parse()
		self.check_arch(addon_dict['arch'])

		self.id = addon_dict['id']
		self.name = addon_dict['name']
		self.version = addon_dict['version']
		self.type = addon_dict['type']
		self.broken = addon_dict['broken']
		self.path = os.path.dirname(info_file)
		self.deprecated = addon_dict['deprecated']
		self.import_name = addon_dict['import_name']
		self.import_entry_point = addon_dict['import_entry_point']
		self.import_preload = addon_dict['import_preload']
		self.seekers = addon_dict['seekers']
		self.shortcuts = addon_dict['shortcuts']
		self.tmp_path = config.plugins.archivCZSK.tmpPath.value
		self.data_path = os.path.join(config.plugins.archivCZSK.dataPath.getValue(), self.id)
		self.description = addon_dict['description']

		# create data_path(profile folder)
		util.make_path(self.data_path)

		self.requires = addon_dict['requires']
		self.image = os.path.join(self.path, 'icon.png')

		#changelog
		if os.path.isfile(os.path.join(self.path, 'changelog.txt')):
			self.changelog_path = os.path.join(self.path, 'changelog.txt')
		elif os.path.isfile(os.path.join(self.path, 'Changelog.txt')):
			self.changelog_path = os.path.join(self.path, 'Changelog.txt')
		else:
			self.changelog_path = None

	def get_description(self, lang_id):
		if lang_id in self.description:
			return self.description[lang_id]
		elif lang_id == 'sk' and 'cs' in self.description:
			return self.description['cs']
		elif lang_id == 'cs' and 'sk' in self.description:
			return self.description['sk']
		else:
			return self.description.get('en', u'')


	def __repr__(self):
		return "AddonInfo(%s)" % ('/'.join(self.path.split('/')[-2:]))


	def close(self):
		self.addon = None

	def check_arch(self, arch):
		if arch == 'all' or arch == stbinfo.hw_arch:
			return True

		raise UnsupportedArchException("Addon works only on %s architecture" % arch)

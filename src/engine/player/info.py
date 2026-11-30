# -*- coding: utf-8 -*-
'''
Created on 22.12.2012

@author: marko
'''
import os, traceback
from ..tools.logger import log
from ...compat import DMM_IMAGE

GSTREAMER_PATH = '/usr/lib/gstreamer-0.10'
GSTREAMER10_PATH = '/usr/lib/gstreamer-1.0'
LIB_PATH = '/usr/lib'
GSTPLAYER_PATHS = ('/usr/bin/gstplayer', '/usr/bin/gstplayer_gst-1.0', '/usr/bin/gstplayer2')
EXTEPLAYER3_PATH = '/usr/bin/exteplayer3'
SERVICEAPP_PATH = '/usr/lib/enigma2/python/Plugins/SystemPlugins/ServiceApp/__init__.py'
EXTEPLAYERSERVICE_PATH = '/usr/lib/enigma2/python/Plugins/SystemPlugins/ExteplayerService/__init__.py'

class VideoPlayerInfo(object):
	def __init__(self):
		self.type = 'gstreamer'
		self.version = 0
		if os.path.isdir(GSTREAMER10_PATH):
			print('found gstreamer')
			log.logInfo('Found gstreamer 1.0')
			self.type = 'gstreamer'
			self.version = '1.0'
			self.gstPath = GSTREAMER10_PATH
		elif os.path.isdir(GSTREAMER_PATH):
			print('found gstreamer')
			log.logInfo('Found gstreamer 0.10')
			self.type = 'gstreamer'
			self.version = '0.10'
			self.gstPath = GSTREAMER_PATH

		# check, if there is ServiceApp plugin installed
		if os.path.isfile( SERVICEAPP_PATH ) or os.path.isfile( SERVICEAPP_PATH + 'o' ) or os.path.isfile( SERVICEAPP_PATH + 'c'):
			log.logInfo('Found ServiceApp system plugin')
			self.serviceappAvailable = True
		else:
			log.logInfo('ServiceApp system plugin not found')
			self.serviceappAvailable = False

		# check if there is gstplayer installed
		for bin_name in GSTPLAYER_PATHS:
			if os.path.isfile( bin_name ):
				self.gstplayerAvailable = True
				break
		else:
			self.gstplayerAvailable = False

		# check if there is Exteplayer3 installed
		if os.path.isfile( EXTEPLAYER3_PATH ):
			f = self.getExteplayer3Features()
			if f:
				self.exteplayer3Available = True
				log.logInfo('Found exteplayer3 with features: %s' % f)
			else:
				log.logError('exteplayer3 found but not working properly')
				self.exteplayer3Available = False
		else:
			self.exteplayer3Available = False
			log.logInfo('exteplayer3 not found')

		# check if there is ExteplayerService plugin installed
		if os.path.isfile( EXTEPLAYERSERVICE_PATH ) or os.path.isfile( EXTEPLAYERSERVICE_PATH + 'o' ) or os.path.isfile( EXTEPLAYERSERVICE_PATH + 'c'):
			log.logInfo('Found ExteplayerService plugin version %s' % self.getExteplayerServiceVersion())
			self.exteplayerServiceAvailable = True
		else:
			log.logInfo('ExteplayerService plugin not found')
			self.exteplayerServiceAvailable = False

		# check if there is SubsSupport plugin available
		self.subssupport_version = self.getSubsSupportVersion()
		if self.subssupport_version is not None:
			log.logInfo("Found SubsSupport plugin with version %s" % self.subssupport_version)
		else:
			log.logInfo("SubsSupport plugin not found")

	def getExteplayer3Features(self, bin=None):
		try:
			import subprocess, json

			try:
				data = subprocess.check_output([bin or 'exteplayer3'], shell=False, stderr=subprocess.STDOUT)
			except subprocess.CalledProcessError as ex:
				data = ex.output
			data = data.decode('utf-8')
			if data[-1:] == '\n':
				data = data[:-1]

			lines = list(map(lambda x: x.strip(), data.splitlines()))

			return json.loads(lines[0])['EPLAYER3_EXTENDED']
		except:
			log.logError(traceback.format_exc())
			return {}

	def getExteplayer3Version(self, bin=None):
		f = self.getExteplayer3Features(bin)
		return f.get('version')

	def getSubsSupportVersion(self):
		try:
			from Plugins.Extensions.SubsSupport import __version__
			return __version__
		except:
			try:
				from Plugins.Extensions.SubsSupport import SubsSupport
				return "?"
			except:
				pass

		return None

	def getExteplayerServiceVersion(self):
		try:
			from Plugins.Extensions.ExteplayerService import VERSION
			return VERSION
		except:
			pass

		return None

	def getName(self):
		if self.type == 'gstreamer':
			if self.version == '1.0':
				return 'Gstreamer 1.0'
			return 'GStreamer 0.10'

	def getAvailablePlayersRefs(self, allow_dvb=False):
		ret = [ 4097 ]

		if self.serviceappAvailable:
			if self.gstplayerAvailable:
				ret.append(5001)

			if self.exteplayer3Available:
				ret.append(5002)

		if self.exteplayerServiceAvailable and self.exteplayer3Available:
			ret.append(5003)

		if DMM_IMAGE:
			ret.append(8193)

		if allow_dvb:
			ret.append(1)

		return ret

	def getPlayerNameByStype(self, stype):
		return {
			4097: 'Enigma2 (4097)',
			5001: 'GstPlayer',
			5002: 'Exteplayer3',
			5003: 'ExteplayerService',
			8193: 'DMM Player',
			1: 'DVB',
		}.get(stype, str(stype))


#########################################################################

videoPlayerInfo = VideoPlayerInfo()

#########################################################################

def get_best_available_stype():
	available_refs = videoPlayerInfo.getAvailablePlayersRefs()

	for r in (5003, 5002, 8193):
		if r in available_refs:
			return r

	return 4097

def get_default_stype():
	from ...settings import config
	stype = config.plugins.archivCZSK.videoPlayer.default.value

	if stype == 'auto':
		stype = get_best_available_stype()
		log.debug("Auto-selected best available stype: %s", stype)
	else:
		log.debug("Using configured stype as default: %s", stype)

	return int(stype)

# compatibility with old auto_used_player, when it was enum
def stype2auto_used_player(stype):
	return {
		5001: '1',
		5002: '2',
		8193: '3',
		1: '4'
	}.get(stype, str(stype))


def auto_used_player2stype( player ):
	# enum: 'Default|gstplayer|exteplayer3|DMM|DVB (OE>=2.5)'
	player_mapping = {
		'1': 5001,
		'2': 5002,
		'3': 8193,
		'4': 1
	}

	available_players = videoPlayerInfo.getAvailablePlayersRefs(True)
	try:
		chosen_stype = player_mapping.get(player, int(player))
		log.debug("Chosen stype based on player mapping: %s", chosen_stype)
	except:
		chosen_stype = 0

	if chosen_stype == 0:
		log.debug("Selecting default stype based on global config")
		# select player based on global config
		chosen_stype = get_default_stype()
	elif chosen_stype not in available_players:
		log.debug("Chosen stype not available, selecting default stype")
		# select player based on global config
		chosen_stype = get_default_stype()

	return chosen_stype

#########################################################################

# Copyright (c) 2013 Shotgun Software Inc.
#
# CONFIDENTIAL AND PROPRIETARY
#
# This work is provided "AS IS" and subject to the Shotgun Pipeline Toolkit
# Source Code License included in this distribution package. See LICENSE.
# By accessing, using, copying or modifying this work you indicate your
# agreement to the Shotgun Pipeline Toolkit Source Code License. All rights
# not expressly granted therein are reserved by Shotgun Software Inc.

import sgtk
import os
import nuke

# standard toolkit logger
logger = sgtk.platform.get_logger(__name__)


class NukeTemplateHandler:
    """
    Main application
    """

    def __init__(self):
        """
        Constructor
        """

        self.app = sgtk.platform.current_bundle()

    def check_for_placeholder(self, event):
        """A loaded script that holds the Hiero export's
        createTemplatePlaceholder node is converted (generate_template).
        Called by tk-nuke's single load dispatcher with the event, whose
        has_node() walks the graph once for every subscriber; never on a
        farm. An empty script is NOT handled here: new shot scripts are
        built by tk-nuke-projectsettings' ShotBootstrap.

        The pipeline settings (OCIO, fps, range, format, plate Read) follow
        from tk-nuke-projectsettings, subscribed after this app: the
        converted script has never had settings, so they are all applied
        once its ShotGrid data is fetched. (This app used to call
        apply_settings() itself, synchronously, to dodge the callback
        order of two separate onScriptLoad registrations.)"""
        if not event.gui:
            return
        if event.has_node("ModifyMetaData", "createTemplatePlaceholder"):
            logger.info("Placeholder node found. Initiating template generation...")
            try:
                self.generate_template()
            finally:
                # the pasted template can bring write-node placeholders
                event.invalidate()

    def generate_template(self):
        # Script to process nodes
        # nuke.message("Current Context: %s" % self._app.context)
        all_nodes = nuke.allNodes()

        # Creating variable
        write_node = ""

        # Handling for when no viewer node exists
        viewer_node = False

        # Delete unnecessary nodes
        for node in all_nodes:
            if node.Class() == "Group":
                # any Group without the tag knob used to raise KeyError here
                if "isShotGridWriteNode" in node.knobs():
                    write_node = nuke.toNode(node.name())
            if node.name() == "ShotGridWriteNodePlaceholder":
                write_node = nuke.toNode(node.name())
            if node.Class() == "Viewer":
                viewer_node = nuke.toNode(node.name())

            if (
                not node.Class()
                in [
                    "Read",
                    "WriteTank",
                    "Group",
                    "ShotgunWriteNodePlaceholder",
                    "createTemplatePlaceholder",
                    "Merge",
                    "TimeOffset",
                    "Viewer",
                ]
                and not node.name() == "ShotGridWriteNodePlaceholder"
            ):
                nuke.delete(node)

        ### Replacing nodes
        # Calculating ShotGrid template paths
        template_path = self.app.get_template("template_nuke_script")
        current_path = nuke.root().name()
        template_path = template_path.apply_fields(current_path)
        template_path = template_path.replace(os.sep, "/")

        # Pasting template file
        nuke.nodePaste(template_path)
        template = nuke.selectedNodes()

        # Get current location of read node (the Hiero exporter writes the
        # plate as the first Read; don't depend on it being called Read1)
        read_node = nuke.toNode("Read1")
        if read_node is None:
            reads = [n for n in nuke.allNodes("Read") if n not in template]
            read_node = reads[0] if reads else None
        plate_noop = nuke.toNode("plateNoOp")
        if read_node is None or plate_noop is None:
            logger.warning(
                "SX template: no plate Read or no plateNoOp in %s - pasted "
                "template left unwired" % template_path
            )
            return
        read_node_x = read_node["xpos"].value()
        read_node_y = read_node["ypos"].value()

        # Get current location of dot
        xplate_no_op = plate_noop["xpos"].value()
        yplate_no_op = plate_noop["ypos"].value()

        # Calculate postion adjustment
        x_difference = xplate_no_op - read_node_x
        y_difference = yplate_no_op - read_node_y

        # Replace pasted nodes
        for node in template:
            x_pos = node["xpos"].value()
            y_pos = node["ypos"].value()
            node["xpos"].setValue(x_pos - x_difference)
            node["ypos"].setValue(y_pos - y_difference + 25)

        ### Reconnecting nodes
        # Connect read node
        plate_noop.setInput(0, read_node)
        nuke.delete(plate_noop)

        # Reposition write node
        write_no_op = nuke.toNode("writeNoOp")
        if write_no_op is None:
            return
        x_write_no_op = write_no_op["xpos"].value()
        y_write_no_op = write_no_op["ypos"].value()

        if not write_node == "":
            write_node.setInput(0, write_no_op)
            write_node["xpos"].setValue(x_write_no_op)
            write_node["ypos"].setValue(y_write_no_op)

        nuke.delete(write_no_op)

        # Reposition viewer node
        if viewer_node:
            viewer_node["xpos"].setValue(x_write_no_op)
            viewer_node["ypos"].setValue(y_write_no_op + 200)

        # Unselect all nodes
        for node in nuke.selectedNodes():
            node["selected"].setValue(False)

        logger.info("SX template: converted Hiero placeholder script")

    def add_callbacks(self):
        """Subscribe to tk-nuke's single load dispatcher (first, so the
        script is converted before other apps look at it)."""
        events = getattr(self.app.engine, "script_events", None)
        if events is None:
            logger.warning("tk-nuke-template: this tk-nuke has no script_events (needs the "
                           "SlateX fork); Hiero placeholder scripts are not converted on open")
            return
        events.subscribe("load", self.app.instance_name, self.check_for_placeholder, order=10)

    def remove_callbacks(self):
        events = getattr(self.app.engine, "script_events", None)
        if events is not None:
            events.unsubscribe("load", self.app.instance_name, self.check_for_placeholder)

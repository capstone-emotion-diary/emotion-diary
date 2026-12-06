package com.capstone.emotiondiary.models;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.head;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

class DeviceModelControllerTest {
  private static final String BASE = "/api/device-models/v1/";
  private static final String EXAMPLE = "identity/qwen.gguf.part000.gz";
  private final byte[] bytes = {31, -117, 8, 9, 10};
  @TempDir Path root;
  private MockMvc mvc;

  @BeforeEach
  void setup() throws Exception {
    Files.createDirectories(root.resolve("identity"));
    Files.write(root.resolve(EXAMPLE), bytes);
    mvc = MockMvcBuilders.standaloneSetup(new DeviceModelController(root.toString())).build();
  }

  @Test
  void sendsStoredBytesWithLengthAndRangeSupport() throws Exception {
    mvc.perform(get(BASE + EXAMPLE))
        .andExpect(status().isOk())
        .andExpect(content().bytes(bytes))
        .andExpect(header().string("Content-Type", "application/octet-stream"))
        .andExpect(header().doesNotExist("Content-Encoding"));
    mvc.perform(head(BASE + EXAMPLE))
        .andExpect(status().isOk())
        .andExpect(header().string("Content-Length", "5"));
    mvc.perform(get(BASE + EXAMPLE).header("Range", "bytes=1-2"))
        .andExpect(status().isPartialContent())
        .andExpect(header().string("Content-Range", "bytes 1-2/5"))
        .andExpect(content().bytes(new byte[] {-117, 8}));
  }

  @Test
  void restrictsGroupFilenameAndPartToVersionedInventory() throws Exception {
    for (String invalid :
        new String[] {
          "identity/notes.txt", "identity/qwen.gguf.part017.gz", "identity/cleaner.gguf.part000.gz"
        }) {
      Files.write(root.resolve(invalid), bytes);
      mvc.perform(get(BASE + invalid)).andExpect(status().isNotFound());
    }
    mvc.perform(get(BASE + "identity/e5.onnx.part000.gz")).andExpect(status().isNotFound());
    mvc.perform(get(BASE + "other/qwen.gguf.part000.gz")).andExpect(status().isNotFound());
    MockMvc disabled = MockMvcBuilders.standaloneSetup(new DeviceModelController("")).build();
    disabled.perform(get(BASE + EXAMPLE)).andExpect(status().isNotFound());
  }
}

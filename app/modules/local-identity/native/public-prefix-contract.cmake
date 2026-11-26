set(LOCAL_IDENTITY_LINK_CONTRACT
    "${CMAKE_CURRENT_LIST_DIR}/../link-contract.json" CACHE FILEPATH "Packaged public identity policies")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${LOCAL_IDENTITY_LINK_CONTRACT}")
file(READ "${LOCAL_IDENTITY_LINK_CONTRACT}" contract_json)
string(JSON identity_legacy_system GET "${contract_json}" system)
string(JSON identity_input_guide GET "${contract_json}" inputGuide)
string(JSON identity_compact_system GET "${contract_json}" compactSystem)
configure_file("${CMAKE_CURRENT_LIST_DIR}/public-prefix-contract.hpp.in"
               "${CMAKE_CURRENT_BINARY_DIR}/public-prefix-contract.hpp" @ONLY NEWLINE_STYLE UNIX)

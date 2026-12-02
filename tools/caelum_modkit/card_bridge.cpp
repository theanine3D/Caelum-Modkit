// Use the player's actual regional normalization before editing a common table.
#include "../../caelum/runtime/canonical_card.h"
#include "bridge_main.h"
#include <filesystem>
#include <fstream>
#include <iostream>
#include <vector>
BRIDGE_MAIN{
    try{
        if(argc!=4)throw std::runtime_error("Expected region, input table and output table.");
        int region=std::stoi(argv[1]);
        if(region<1 || region>3)throw std::runtime_error("Unknown card source region.");
        std::ifstream input(std::filesystem::path(argv[2]),std::ios::binary|std::ios::ate);
        if(!input || input.tellg()!=207584)throw std::runtime_error("Expected complete 700-record stock table and footer.");
        std::vector<unsigned char> bytes(207584);input.seekg(0);
        if(!input.read(reinterpret_cast<char*>(bytes.data()),bytes.size()))throw std::runtime_error("Truncated card table.");
        CPUState cpu{};cpu.ram=bytes.data();cpu.ram_size=static_cast<u32>(bytes.size());
        if(!pso_canonical_card_rules(&cpu,GC_RAM_BASE,region,0))throw std::runtime_error("Unrecognized regional card data.");
        std::ofstream output(std::filesystem::path(argv[3]),std::ios::binary);
        if(!output.write(reinterpret_cast<const char*>(bytes.data()),bytes.size()))throw std::runtime_error("Cannot write normalized table.");
        return 0;
    }catch(const std::exception& error){std::cerr<<error.what()<<"\n";return 1;}
}
